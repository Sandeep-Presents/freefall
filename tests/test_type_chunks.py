"""`type` chunks are capped in UTF-16 code units, not Python characters."""
from freefall.act.events import TYPE_CHUNK, HeldState, plan_events
from freefall.commands import parse_line


def unicode_events(text: str):
    return plan_events(parse_line('type "' + text + '"'), None, HeldState())


def units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def test_type_chunks_count_utf16_units_not_characters():
    text = "\U0001F600" * 11  # 22 UTF-16 units: one chunk of 20 would be too long
    events = unicode_events(text)
    assert all(units(e.text or "") <= TYPE_CHUNK for e in events)
    assert "".join(e.text or "" for e in events) == text


def test_type_chunks_never_split_a_character():
    text = "a\U0001F600b" * 9
    events = unicode_events(text)
    assert all(units(e.text or "") <= TYPE_CHUNK for e in events)
    assert "".join(e.text or "" for e in events) == text


def test_type_chunks_keep_ascii_chunking():
    events = unicode_events("x" * 45)
    assert [len(e.text) for e in events] == [20, 20, 5]
