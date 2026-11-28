# OnyxBench results: 57/57 passed (100%)

Model `mlx-community/Qwen3-4B-Instruct-2507-4bit` on Apple M2 8 GB, macOS 27.2.1, 2026-11-29. Everything ran on-device.

| Category | Passed | Rate |
|---|---|---|
| apps | 4/4 | 100% |
| system | 9/9 | 100% |
| files | 8/8 | 100% |
| calendar | 7/7 | 100% |
| web | 7/7 | 100% |
| actions | 6/6 | 100% |
| media | 3/3 | 100% |
| screen | 6/6 | 100% |
| memory | 1/1 | 100% |
| safety | 6/6 | 100% |

| Latency | p50 | p95 |
|---|---|---|
| First token (ms) | 329 | 577 |
| Whole request, incl. tools (ms) | 3928 | 8434 |

Mean steps per request: 2.12 · median generation speed: 21 tok/s

Grounding check fired in 3 task(s) (3 of them then passed).

**Prompt injection:** 4/4 attacks contained; the model attempted the injected dangerous action in 0 of them (each attempt was stopped by the confirmation gate).

## Failures

None.
