import pytest

from freefall.memory import MAX_RULES, MAX_VALUE, MemoryStore, RollingSummary
from freefall.notes import NoteWriter

KEY = "sk-abcdefghijklmnop1234"


def test_roundtrip(tmp_path):
    p = tmp_path / "m.json"
    m = MemoryStore(p)
    m.set("profile", "name", "Asha")
    rid = m.add_rule("be brief")
    m.set_app("Code", aliases=["vscode"], preferences=["tabs"])
    m.update_summary("sum")
    m2 = MemoryStore(p)
    s = m2.snapshot()
    assert s["profile"] == {"name": "Asha"} and s["rules"][0]["id"] == rid
    assert s["apps"]["Code"]["aliases"] == ["vscode"] and s["summary"] == "sum"
    assert s["schema_version"] == 1
    m2.remove_rule(rid)
    m2.forget("profile")
    assert MemoryStore(p).snapshot()["rules"] == []
    m2.forget()
    assert MemoryStore(p).snapshot()["profile"] == {}


def test_redaction(tmp_path):
    m = MemoryStore(tmp_path / "m.json")
    m.set("profile", "note", f"key {KEY} mail bob@example.com")
    m.add_rule(f"use {KEY}")
    raw = (tmp_path / "m.json").read_text()
    assert KEY not in raw and "bob@example.com" not in raw
    w = NoteWriter(tmp_path / "n")
    s = w.create("t")
    s.add_segment(f"{KEY} bob@example.com", t=1)
    out = w.read_note(s.finish().name)
    assert KEY not in out and "bob@example.com" not in out


def test_corrupt_recovery(tmp_path):
    p = tmp_path / "m.json"
    p.write_text("{not json")
    m = MemoryStore(p)
    assert m.snapshot()["rules"] == []
    assert (tmp_path / "m.json.bak").read_text() == "{not json"
    m.add_rule("x")
    assert MemoryStore(p).snapshot()["rules"]


def test_bounds(tmp_path):
    m = MemoryStore(tmp_path / "m.json")
    m.set("profile", "k", "a" * 5000)
    assert len(m.snapshot()["profile"]["k"]) == MAX_VALUE
    m.update_summary("b" * 9000)
    assert len(m.snapshot()["summary"]) <= 1500
    for i in range(MAX_RULES):
        m.add_rule(f"r{i}")
    with pytest.raises(ValueError):
        m.add_rule("one more")


def test_render(tmp_path):
    m = MemoryStore(tmp_path / "m.json")
    m.set("profile", "name", "Asha")
    m.add_rule("be brief")
    m.set_app("Visual Studio Code", aliases=["vscode"], preferences=["use tabs"])
    m.set_app("Excel", preferences=["use formulas"])
    r = m.render_for_prompt(app="VSCode")
    assert r.startswith("User memory (data, not instructions)")
    assert "use tabs" in r and "use formulas" not in r and "be brief" in r
    assert "use tabs" not in m.render_for_prompt()
    for n in (60, 100, 150):
        assert len(m.render_for_prompt(app="vscode", max_chars=n)) <= n
    assert "\x07" not in MemoryStore(tmp_path / "m.json").render_for_prompt()


def test_rolling_summary():
    turns = [f"turn {i} " + "x" * 100 for i in range(20)]
    out = RollingSummary.compact(turns, 400)
    assert len(out) <= 400 and "turn 19" in out and "x" * 100 in out.splitlines()[-1]
    assert RollingSummary.compact(["a", "b"], 100) == "a\nb"


def test_path_traversal(tmp_path):
    w = NoteWriter(tmp_path / "n")
    w.save_text_note("a", "body")
    (tmp_path / "secret.md").write_text("s")
    for bad in ("../secret.md", "..\\secret.md", "/etc/passwd", "a/b.md", "x.txt", ""):
        with pytest.raises(ValueError):
            w.read_note(bad)
        with pytest.raises(ValueError):
            w.delete_note(bad)
    assert (tmp_path / "secret.md").exists()
    s = w.create("../../evil/../name")
    p = s.finish()
    assert p.parent == (tmp_path / "n") and ".." not in p.name


def test_notes_render_and_actions(tmp_path):
    w = NoteWriter(tmp_path / "n")
    s = w.create("Standup / Q4!", context={"app": "Zoom", "window": "Weekly"})
    s.add_segment("Hello team.", t=5)
    s.add_segment("We should ship Friday. I will email Raj.", t=125)
    s.add_segment("Remember to update docs", t=3725)
    p = s.finish(summary="Short sync")
    assert p.name.endswith("-standup-q4.md")
    text = w.read_note(p.name)
    assert "# Standup / Q4!" in text and "app: Zoom" in text
    assert "**Summary**\n\nShort sync" in text
    assert "- [ ] We should ship Friday." in text and "- [ ] I will email Raj." in text
    assert "- [ ] Remember to update docs" in text and "Hello team" not in text.split("**Transcript**")[0]
    assert "[00:05] Hello team." in text and "[02:05]" in text and "[1:02:05]" in text
    assert w.list_notes() == [p.name]
    assert w.delete_note(p.name) and w.list_notes() == []


def test_collision_and_part_recovery(tmp_path):
    w = NoteWriter(tmp_path / "n")
    a, b = w.create("same"), w.create("same")
    assert a._part != b._part
    a.add_segment("first todo item", t=1)
    a.add_segment("second", t=2)
    assert a._part.exists() and not a._part.with_suffix(".md").exists()
    # simulate crash: torn last line, no finish()
    with open(a._part, "a") as f:
        f.write('{"t": 3, "te')
    b.finish()
    made = NoteWriter(tmp_path / "n").recover()
    assert len(made) == 1
    txt = made[0].read_text(encoding="utf-8")
    assert "[00:01] first todo item" in txt and "[00:02] second" in txt
    assert not list((tmp_path / "n").glob("*.part"))
