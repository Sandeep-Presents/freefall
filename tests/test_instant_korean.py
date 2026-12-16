"""Korean instant commands: common phrases matched by exact phrasing after
spacing, final punctuation and polite endings are normalized, with the same
intents, browser-only rules, quotes rule and safety gate as the English
grammar. No TCP, model or real input."""

import asyncio

import pytest

from brain_host import as_brain_host
from test_instant import NoNetwork, ack, client, send, until

from freefall import instant
from freefall.commands import parse_line
from freefall.safety.gate import SafetyGate

MAC = {
    "find": ("cmd", "f"),
    "back": ("cmd", "["),
    "forward": ("cmd", "]"),
    "reload": ("cmd", "r"),
    "new_tab": ("cmd", "t"),
    "close_tab": ("cmd", "w"),
    "undo": ("cmd", "z"),
    "copy": ("cmd", "c"),
    "paste": ("cmd", "v"),
}
OTHER = {
    "find": ("control", "f"),
    "back": ("alt", "left"),
    "forward": ("alt", "right"),
    "reload": ("control", "r"),
    "new_tab": ("control", "t"),
    "close_tab": ("control", "w"),
    "undo": ("control", "z"),
    "copy": ("control", "c"),
    "paste": ("control", "v"),
}

PHRASES = [
    ("찾기", "find"),
    ("페이지에서 찾기", "find"),
    ("페이지 내 찾기", "find"),
    ("현재 페이지에서 찾기", "find"),
    ("이 페이지에서 찾기", "find"),
    ("페이지에서 검색", "find"),
    ("찾기 창 열기", "find"),
    ("뒤로", "back"),
    ("뒤로 가기", "back"),
    ("뒤로 가줘", "back"),
    ("뒤로 가세요", "back"),
    ("뒤로 돌아가줘", "back"),
    ("이전 페이지", "back"),
    ("이전 페이지로 돌아가기", "back"),
    ("앞으로", "forward"),
    ("앞으로 가기", "forward"),
    ("앞으로 가줘", "forward"),
    ("앞으로 이동해 주세요", "forward"),
    ("새로고침", "reload"),
    ("새로고침해줘", "reload"),
    ("새로고침해 주세요.", "reload"),
    ("새로 고침", "reload"),
    ("새로고쳐주세요", "reload"),
    ("페이지 새로고침", "reload"),
    ("리프레시", "reload"),
    ("새 탭", "new_tab"),
    ("새탭", "new_tab"),
    ("새 탭 열기", "new_tab"),
    ("새 탭 열어줘", "new_tab"),
    ("새 탭을 열어주세요", "new_tab"),
    ("새로운 탭", "new_tab"),
    ("탭 닫기", "close_tab"),
    ("탭 닫아줘", "close_tab"),
    ("현재 탭 닫기", "close_tab"),
    ("이 탭을 닫아주세요", "close_tab"),
    ("활성 탭 닫기", "close_tab"),
    ("실행 취소", "undo"),
    ("실행취소", "undo"),
    ("실행 취소해줘", "undo"),
    ("되돌리기", "undo"),
    ("되돌려줘", "undo"),
    ("복사", "copy"),
    ("복사해줘", "copy"),
    ("복사해 주세요", "copy"),
    ("붙여넣기", "paste"),
    ("붙여넣어", "paste"),
    ("붙여넣어줘", "paste"),
    ("붙여넣기 해 주세요", "paste"),
]


@pytest.mark.parametrize("text, name", PHRASES)
def test_korean_shortcut_phrases_map_to_one_chord_per_platform(text, name):
    # In a browser (all but undo, copy and paste match only there).
    mac = instant.match(text, platform="macos", app="Safari")
    win = instant.match(text, platform="windows", app="chrome.exe")
    assert mac is not None and mac.kind == "press" and mac.keys == MAC[name], text
    assert win is not None and win.kind == "press" and win.keys == OTHER[name], text
    assert instant.match(text, platform="linux", app="Firefox").keys == OTHER[name]


@pytest.mark.parametrize(
    "text, kind, extra",
    [
        ("스크롤 아래로", "scroll", dict(dy=360)),
        ("스크롤 아래로 내려줘", "scroll", dict(dy=360)),
        ("스크롤 아래로 내려주세요.", "scroll", dict(dy=360)),
        ("스크롤 내려", "scroll", dict(dy=360)),
        ("스크롤 좀 내려줘", "scroll", dict(dy=360)),
        ("스크롤을 아래로 내려주세요", "scroll", dict(dy=360)),
        ("아래로 스크롤해줘", "scroll", dict(dy=360)),
        ("아래로 내려줘", "scroll", dict(dy=360)),
        ("스크롤 다운", "scroll", dict(dy=360)),
        ("스크롤 위로", "scroll", dict(dy=-360)),
        ("스크롤 올려줘", "scroll", dict(dy=-360)),
        ("위로 스크롤해 주세요", "scroll", dict(dy=-360)),
        ("스크롤 업", "scroll", dict(dy=-360)),
        ("스크롤 조금 내려줘", "scroll", dict(dy=120)),
        ("스크롤 조금만 올려줘", "scroll", dict(dy=-120)),
        ("조금 더 내려줘", "scroll", dict(dy=120)),
        ("좀 더 올려줘", "scroll", dict(dy=-120)),
        ("스크롤 많이 내려줘", "scroll", dict(dy=960)),
        ("많이 올려줘", "scroll", dict(dy=-960)),
        ("맨 위로", "scroll", dict(pages=-10.0)),
        ("맨 위로 올려줘", "scroll", dict(pages=-10.0)),
        ("스크롤 맨 위로", "scroll", dict(pages=-10.0)),
        ("페이지 맨 위로", "scroll", dict(pages=-10.0)),
        ("맨 아래로", "scroll", dict(pages=10.0)),
        ("맨 아래로 내려주세요", "scroll", dict(pages=10.0)),
        ("스크롤 맨 아래로", "scroll", dict(pages=10.0)),
        ("페이지 맨 아래로", "scroll", dict(pages=10.0)),
        ("페이지 아래로", "scroll", dict(pages=1.0)),
        ("한 페이지 내려줘", "scroll", dict(pages=1.0)),
        ("페이지 다운", "scroll", dict(pages=1.0)),
        ("페이지 위로", "scroll", dict(pages=-1.0)),
        ("한 페이지 올려줘", "scroll", dict(pages=-1.0)),
        ("반 페이지 내려줘", "scroll", dict(pages=0.5)),
        ("반 페이지 올려줘", "scroll", dict(pages=-0.5)),
        ("한 페이지 더", "scroll", dict(pages=1.0)),
        ("한 화면 더", "scroll", dict(pages=1.0)),
        ("다음 탭", "press", dict(keys=("control", "tab"))),
        ("다음 탭으로 가줘", "press", dict(keys=("control", "tab"))),
        ("이전 탭", "press", dict(keys=("control", "shift", "tab"))),
        ("이전 탭으로 이동해줘", "press", dict(keys=("control", "shift", "tab"))),
        ("확대", "press", dict(keys=("cmd", "="))),
        ("확대해 주세요", "press", dict(keys=("cmd", "="))),
        ("줌 인", "press", dict(keys=("cmd", "="))),
        ("축소", "press", dict(keys=("cmd", "-"))),
        ("축소해줘", "press", dict(keys=("cmd", "-"))),
        ("줌 아웃", "press", dict(keys=("cmd", "-"))),
        ("클릭", "click", dict(count=1, button="left")),
        ("클릭해줘", "click", dict(count=1, button="left")),
        ("여기 클릭", "click", dict(count=1, button="left")),
        ("여기를 클릭해주세요", "click", dict(count=1, button="left")),
        ("눌러줘", "click", dict(count=1, button="left")),
        ("더블클릭", "click", dict(count=2)),
        ("더블 클릭해줘", "click", dict(count=2)),
        ("두 번 클릭", "click", dict(count=2)),
        ("우클릭", "click", dict(button="right")),
        ("우 클릭해줘", "click", dict(button="right")),
        ("오른쪽 클릭", "click", dict(button="right")),
        ("마우스 오른쪽 클릭", "click", dict(button="right")),
    ],
)
def test_korean_grammar_matches(text, kind, extra):
    m = instant.match(text, platform="macos", app="Safari")
    assert m is not None and m.kind == kind, text
    for k, v in extra.items():
        assert getattr(m, k) == v, text


def test_korean_zoom_uses_control_off_macos():
    assert instant.match("확대", platform="windows").keys == ("control", "=")
    assert instant.match("축소", platform="linux").keys == ("control", "-")


@pytest.mark.parametrize("text", ["스크롤 아래로", "스크롤 위로"])
@pytest.mark.parametrize("extra", ["", "!", "?", "。", "！", "？", "~"])
def test_korean_trailing_punctuation_is_ignored(text, extra):
    m = instant.match(text + extra)
    assert m is not None and m.kind == "scroll"


@pytest.mark.parametrize(
    "text",
    [
        "스크롤  아래로",
        "스크롤\t아래로",
        "스크롤\u00a0아래로",
        "스크롤 아래로",
        "제발 스크롤 아래로",
        "스크롤 아래로 부탁해요",
        "스크롤 아래로 부탁드려요",
        "스크롤 아래로 주세요",
    ],
)
def test_korean_spacing_and_politeness_variants_match(text):
    assert instant.match(text) == instant.Intent("scroll", dy=360)


@pytest.mark.parametrize(
    "text",
    [
        "찾기",
        "뒤로",
        "뒤로 가줘",
        "앞으로",
        "새로고침",
        "새 탭",
        "탭 닫기",
    ],
)
@pytest.mark.parametrize("app", ["Xcode", "Mail", "Visual Studio Code", "Finder", "", None])
def test_korean_browser_shortcuts_go_to_the_model_outside_a_browser(text, app):
    for platform in ("macos", "windows", "linux"):
        assert instant.match(text, platform=platform, app=app) is None, (app, text, platform)


@pytest.mark.parametrize("app", ["Xcode", "Mail", "Visual Studio Code", None])
def test_korean_undo_copy_and_paste_stay_global(app):
    assert instant.match("실행 취소", platform="macos", app=app).keys == ("cmd", "z")
    assert instant.match("복사", platform="windows", app=app).keys == ("control", "c")
    assert instant.match("붙여넣기", platform="macos", app=app).keys == ("cmd", "v")


@pytest.mark.parametrize(
    "text",
    [
        "스크롤 아래로 내려가서 버튼 클릭해줘",
        "스크롤 아래에 있는 버튼 눌러줘",
        "뒤로 가서 로그인해줘",
        "뒤로 가고 싶어",
        "새로고침하면 될까?",
        "새로고침 후에 확인해줘",
        "새 탭에서 열어줘",
        "새 탭에 북마크해줘",
        "탭 닫기 전에 저장해줘",
        "이 페이지를 북마크해줘",
        "페이지를 인쇄해줘",
        "복사한 내용 붙여넣어줘",
        "실행 취소할 수 있어?",
        "확대해서 보여줘",
        "클릭한 다음 기다려줘",
        "우클릭 메뉴 열어줘",
        "더블클릭이 안 돼",
        "맨 위로 올라가서 로그인해줘",
        "다음 탭에서 확인해줘",
        "스크롤",
        "취소",  # could be a dialog's Cancel: not mapped
        "검색",  # could be a web search
        "다음 페이지",  # could be the next page of results
        "새 창",  # a window, not a tab
        "창 닫기",  # outside a browser this closes a window
        '"복사"',  # quoted: words to act on, never a shortcut
        "'뒤로'",
        "“새로고침”",
        "‘실행 취소’",
    ],
)
def test_korean_longer_ambiguous_or_quoted_requests_go_to_the_model(text):
    assert instant.match(text, platform="macos", app="Safari") is None


def test_korean_repeat_and_a_little_more_only_within_15_s_of_a_scroll():
    last = (100.0, 0, 360)
    for text in ("다시", "다시 해줘", "한 번 더", "다시 한 번", "계속", "이어서", "한 화면 더"):
        again = instant.match(text, last_scroll=last, now=114.9)
        assert again is not None and again.kind == "repeat" and again.scale == 1.0, text
    for text in ("조금 더", "좀 더", "조금만 더", "살짝 더", "스크롤 좀 더"):
        more = instant.match(text, last_scroll=last, now=101)
        assert more is not None and more.kind == "repeat" and more.scale == 0.5, text
    assert instant.plan(instant.match("조금 더", last_scroll=last, now=101), 200, 100) == ["scroll 100 50 0 180"]
    assert instant.plan(instant.match("다시", last_scroll=last, now=101), 200, 100) == ["scroll 100 50 0 360"]
    assert instant.match("다시", last_scroll=last, now=115.1) is None
    assert instant.match("조금 더", last_scroll=(100.0, 0, 0), now=101) is None
    assert instant.match("다시") is None
    # A recent scroll is repeated in its own direction ("another page").
    up = instant.match("한 페이지 더", last_scroll=(100.0, 0, -680), now=105.0)
    assert up is not None and up.kind == "repeat" and instant.plan(up, 1280, 800) == ["scroll 640 400 0 -680"]


def test_korean_plan_lines_parse_and_use_the_pointer():
    assert instant.plan(instant.match("스크롤 아래로", platform="macos"), 640, 400) == ["scroll 320 200 0 360"]
    assert instant.plan(instant.match("맨 위로"), 640, 400) == ["scroll 320 200 0 -3400"]
    assert instant.plan(instant.match("맨 아래로"), 640, 400) == ["scroll 320 200 0 3400"]
    assert instant.plan(instant.match("한 페이지 내려줘"), 640, 400) == ["scroll 320 200 0 340"]
    assert instant.plan(instant.match("반 페이지 위로"), 640, 400) == ["scroll 320 200 0 -170"]
    assert instant.plan(instant.match("클릭"), 640, 400, (10, 20)) == ["click 10 20"]
    assert instant.plan(instant.match("더블클릭"), 640, 400, (10, 20)) == ["double 10 20"]
    assert instant.plan(instant.match("우클릭"), 640, 400, (10, 20)) == ["click 10 20 right"]
    with pytest.raises(instant.InstantError):
        instant.plan(instant.match("클릭"), 640, 400, None)
    lines = [
        instant.plan(instant.match(text, platform="macos", app="Safari"), 640, 400, (10, 20))[0]
        for text in ("스크롤 아래로", "뒤로", "새로고침", "새 탭", "탭 닫기", "실행 취소", "복사", "붙여넣기", "확대")
    ]
    for line in lines:
        assert parse_line(line, width=640, height=400).raw == line


@pytest.mark.parametrize("platform", ["macos", "windows"])
def test_korean_shortcut_lines_go_through_the_same_gate(monkeypatch, platform):
    as_brain_host(monkeypatch, platform)
    gate = SafetyGate(platform=platform)
    for text in ("찾기", "뒤로", "앞으로", "새로고침", "새 탭", "탭 닫기", "실행 취소", "복사", "붙여넣기"):
        line = instant.plan(instant.match(text, platform=platform, app="Google Chrome"), 640, 400)[0]
        assert line.startswith("press ")
        verdict = asyncio.run(gate.check(parse_line(line, width=640, height=400)))
        assert verdict.action == "allow" or (text == "탭 닫기" and verdict.action == "confirm"), (text, line, verdict)
    # Closing a tab is a close combo: the gate asks, as it does for `press cmd+w` from a model.
    closing = instant.plan(instant.match("탭 닫기", platform=platform, app="Google Chrome"), 640, 400)[0]
    assert asyncio.run(gate.check(parse_line(closing, width=640, height=400))).action == "confirm"


def test_korean_scroll_runs_with_no_model_and_through_the_gate(monkeypatch):
    as_brain_host(monkeypatch, "macos")
    net = NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "input.text.append", text="스크롤 아래로")
            started = await until(ws, "computer.safety.started")
            finished = await until(ws, "computer.safety.finished", cmd_id=started["cmd_id"])
            assert finished["outcome"] == "allow"
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "scroll 64 48 0 360" and c["mode"] == "background"
            await ack(ws, c)
            assert (await until(ws, "task.updated", state="done"))["title"] == "스크롤 아래로"
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())
    assert net.calls == []


def test_korean_browser_shortcut_runs_only_with_a_browser_in_front(monkeypatch):
    as_brain_host(monkeypatch, "macos")
    net = NoNetwork(monkeypatch)

    async def run():
        async with client("background") as (ws, s):
            await send(ws, "client.state", held=[], frontmost_app="Safari")
            await send(ws, "input.text.append", text="뒤로")
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == "press cmd+[" and c["mode"] == "background"
            await ack(ws, c)
            await until(ws, "task.updated", state="done")
            await asyncio.wait_for(s.job, 1)

    asyncio.run(run())
    assert net.calls == []
