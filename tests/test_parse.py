from onyx.agent.parse import VisibleTextStream, parse_output


def test_tagged_call():
    p = parse_output('<tool_call>\n{"name": "open_app", "arguments": {"name": "Safari"}}\n</tool_call>')
    assert [(c.name, c.arguments) for c in p.calls] == [("open_app", {"name": "Safari"})]
    assert p.text == "" and not p.errors


def test_text_then_two_calls():
    raw = 'Sure.\n<tool_call>{"name":"a","arguments":{}}</tool_call><tool_call>{"name":"b","arguments":{"x":1}}</tool_call>'
    p = parse_output(raw)
    assert p.text == "Sure."
    assert [c.name for c in p.calls] == ["a", "b"]


def test_repairs_small_model_mistakes():
    cases = [
        "<tool_call>{'name': 'set_volume', 'arguments': {'level': 30}}</tool_call>",  # single quotes
        '<tool_call>{"name": "set_volume", "arguments": {"level": 30,},}</tool_call>',  # trailing commas
        '<tool_call>{"name": "set_volume", "arguments": "{\\"level\\": 30}"}</tool_call>',  # args as string
        '<tool_call>{"name": "set_volume", "arguments": {"level": 30}}',  # no closing tag
        '{"name": "set_volume", "arguments": {"level": 30}}',  # no tags at all
        '<tool_call>{"name": "set_volume", "parameters": {"level": 30}}</tool_call>',  # wrong key
    ]
    for raw in cases:
        p = parse_output(raw)
        assert len(p.calls) == 1, raw
        assert p.calls[0].arguments == {"level": 30}, raw


def test_bad_json_is_reported_not_crashed():
    p = parse_output("<tool_call>{name: open_app</tool_call>")
    assert not p.calls and p.errors


def test_plain_answer():
    p = parse_output("It's 24 degrees in Pune.")
    assert p.text == "It's 24 degrees in Pune." and not p.calls


def test_stream_hides_tool_calls_across_chunk_boundaries():
    out = []
    s = VisibleTextStream(out.append)
    raw = 'Opening it now. <tool_call>{"name": "open_app", "arguments": {}}</tool_call> Done!'
    for i in range(0, len(raw), 2):  # tags split across chunks
        s.feed(raw[i : i + 2])
    s.flush()
    spoken = "".join(out)
    assert "tool_call" not in spoken and "open_app" not in spoken
    assert spoken.startswith("Opening it now.") and spoken.endswith("Done!")


def test_stream_suppresses_bare_json():
    out = []
    s = VisibleTextStream(out.append)
    s.feed('{"name": "open_app", "arguments": {"name": "Notes"}}')
    s.flush()
    assert out == [] and not s.emitted
