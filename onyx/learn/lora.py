"""Prefix-cached LoRA training: fine-tune with the full 4,700-token tool context on an 8 GB Mac.

Every ONYX training example starts with the same system prompt and 57 tool schemas.
Backpropagating through that shared prefix for every example needs more GPU memory
than an 8 GB M2 has (mlx-lm's stock trainer runs out). Instead:

  1. run the shared prefix through the model once and keep its KV cache (no gradients)
  2. for each example, run only the part after the prefix (the request, tool calls,
     tool results and answer: a few hundred tokens) attending to the cached prefix
  3. backpropagate through that suffix only, with the prompt masked so only ONYX's
     own replies are learned

The model still sees the complete tool context while learning, exactly as it does in
use. The prefix K/V come from the base model and aren't refreshed as the adapter
changes; with LoRA on the last few layers and a small learning rate that drift is
small, and the evaluation gate decides empirically whether the adapter is kept.
"""

from __future__ import annotations

import json
import math
import random
import time
from pathlib import Path


def train_prefix_cached(repo: str, data_dir: Path, adapter_dir: Path, iters: int = 150, num_layers: int = 4,
                        rank: int = 8, scale: float = 20.0, lr: float = 2e-5, max_suffix: int = 900, seed: int = 0,
                        log=print) -> dict:
    import mlx.core as mx
    import mlx.nn as nn
    import mlx.optimizers as optim
    from mlx.utils import tree_flatten
    from mlx_lm import load
    from mlx_lm.models.cache import make_prompt_cache, trim_prompt_cache
    from mlx_lm.tuner.utils import linear_to_lora_layers

    t0 = time.perf_counter()
    model, tok = load(repo)
    model.freeze()
    lora = {"rank": rank, "scale": scale, "dropout": 0.0, "keys": ["self_attn.q_proj", "self_attn.v_proj"]}
    linear_to_lora_layers(model, num_layers, lora)
    n_trainable = sum(v.size for _, v in tree_flatten(model.trainable_parameters()))

    def encode(messages, tools, gen_prompt=False) -> list[int]:
        text = tok.apply_chat_template(messages, tools=tools, tokenize=False, add_generation_prompt=gen_prompt)
        return list(tok.encode(text, add_special_tokens=False))

    examples = [json.loads(l) for l in (Path(data_dir) / "train.jsonl").read_text().splitlines() if l.strip()]
    tools = examples[0]["tools"]
    prefix = encode([examples[0]["messages"][0]], tools)  # the system prompt + tool schemas
    P = len(prefix)

    eos = tok.eos_token_id
    batches = []
    for ex in examples:
        # Build the sequence exactly as inference sees it. Rendering the whole conversation with the
        # chat template would put an empty <think></think> block before the final reply, which this
        # model never generates; training on that would teach it to start emitting think tags.
        ctx = encode(ex["messages"][:-1], tools, gen_prompt=True)
        reply = list(tok.encode(ex["messages"][-1]["content"], add_special_tokens=False)) + [eos]
        full = ctx + reply
        if full[:P] != prefix or len(full) - P > max_suffix + 1:
            continue  # different prefix (shouldn't happen) or too long for memory
        suffix = full[P:]
        # Target j is token P+1+j; learn it only if it's part of the final reply (position >= len(ctx)).
        mask = [1.0 if P + 1 + j >= len(ctx) else 0.0 for j in range(len(suffix) - 1)]
        if sum(mask) > 0:
            batches.append((suffix, mask))
    if not batches:
        raise RuntimeError("No usable training examples")
    log(f"  prefix {P} tokens (cached once) · {len(batches)} examples · median suffix "
        f"{sorted(len(b[0]) for b in batches)[len(batches) // 2]} tokens · {n_trainable / 1e6:.2f}M trainable params")

    cache = make_prompt_cache(model)
    for i in range(0, P, 512):
        model(mx.array(prefix[i : i + 512])[None], cache=cache)
        mx.eval([c.state for c in cache])

    def loss_fn(model, inputs, targets, mask):
        logits = model(inputs, cache=cache)
        ce = nn.losses.cross_entropy(logits.astype(mx.float32), targets) * mask
        return ce.sum() / mask.sum()

    loss_and_grad = nn.value_and_grad(model, loss_fn)
    probe_suffix, probe_mask = batches[0]
    probe = loss_fn(model, mx.array(probe_suffix[:-1])[None], mx.array(probe_suffix[1:])[None], mx.array(probe_mask)[None])
    mx.eval(probe)
    trim_prompt_cache(cache, len(probe_suffix) - 1)
    log(f"  starting loss on its own reply (should be low): {probe.item():.3f}")
    warmup = max(1, iters // 10)
    schedule = optim.join_schedules([optim.linear_schedule(lr * 0.05, lr, warmup),
                                     optim.cosine_decay(lr, max(1, iters - warmup), lr * 0.1)], [warmup])
    opt = optim.Adam(learning_rate=schedule)
    order = list(range(len(batches)))
    rnd = random.Random(seed)
    losses = []
    for step in range(iters):
        if step % len(order) == 0:
            rnd.shuffle(order)
        suffix, mask = batches[order[step % len(order)]]
        inputs = mx.array(suffix[:-1])[None]
        targets = mx.array(suffix[1:])[None]
        m = mx.array(mask)[None]
        loss, grads = loss_and_grad(model, inputs, targets, m)
        opt.update(model, grads)
        mx.eval(model.trainable_parameters(), opt.state, loss)
        trim_prompt_cache(cache, inputs.shape[1])  # back to just the shared prefix
        mx.eval([c.state for c in cache])
        losses.append(loss.item())
        if (step + 1) % 10 == 0 or step == 0:
            recent = sum(losses[-10:]) / len(losses[-10:])
            log(f"  step {step + 1:>4}/{iters}  loss {recent:.3f}  peak mem {mx.get_peak_memory() / 1e9:.2f} GB")

    adapter_dir = Path(adapter_dir)
    adapter_dir.mkdir(parents=True, exist_ok=True)
    mx.save_safetensors(str(adapter_dir / "adapters.safetensors"), dict(tree_flatten(model.trainable_parameters())))
    (adapter_dir / "adapter_config.json").write_text(json.dumps({
        "fine_tune_type": "lora", "num_layers": num_layers, "lora_parameters": lora, "model": repo,
        "trainer": "onyx prefix-cached LoRA",
    }, indent=2))
    return {"seconds": round(time.perf_counter() - t0), "examples": len(batches), "prefix_tokens": P,
            "first_loss": round(sum(losses[:10]) / min(10, len(losses)), 4),
            "last_loss": round(sum(losses[-10:]) / min(10, len(losses)), 4),
            "peak_gb": round(mx.get_peak_memory() / 1e9, 2), "trainable_params": n_trainable}


def main() -> None:  # python -m onyx.learn.lora REPO DATA ADAPTER ITERS
    import sys

    repo, data, adapter, iters = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    out = train_prefix_cached(repo, Path(data), Path(adapter), iters)
    print("RESULT " + json.dumps(out), flush=True)


if __name__ == "__main__":
    main()
