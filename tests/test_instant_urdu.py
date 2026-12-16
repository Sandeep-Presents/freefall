"""Urdu and Roman Urdu instant commands: exact phrases only, matched without
a model, through the same safety gate and browser-only rule as the English
and Spanish phrases. No TCP, model, key or real input."""

import pytest

from freefall import instant


@pytest.mark.parametrize(
    "text, kind, extra",
    [
        ("neeche scroll karo", "scroll", dict(dy=360)),
        ("upar scroll karo", "scroll", dict(dy=-360)),
        ("scroll neeche", "scroll", dict(dy=360)),
        ("zara neechay scroll kar do", "scroll", dict(dy=360)),
        ("نیچے سکرول کرو", "scroll", dict(dy=360)),
        ("اوپر سکرول کرو", "scroll", dict(dy=-360)),
        ("ek page neeche", "scroll", dict(pages=1.0)),
        ("ایک صفحہ اوپر", "scroll", dict(pages=-1.0)),
        ("agla tab", "press", dict(keys=("control", "tab"))),
        ("pichla tab", "press", dict(keys=("control", "shift", "tab"))),
        ("اگلا ٹیب", "press", dict(keys=("control", "tab"))),
        ("click karo", "click", dict(count=1, button="left")),
        ("double click karo", "click", dict(count=2)),
        ("right click karo", "click", dict(button="right")),
        ("کلک کرو", "click", dict(count=1)),
        ("chrome kholo", "open", dict(text="chrome")),
        ("System Settings kholo", "open", dict(text="System Settings")),
        ("likho hello world", "type", dict(text="hello world")),
        ('likho "kal milte hain"', "type", dict(text="kal milte hain")),
        ("لکھو السلام علیکم", "type", dict(text="السلام علیکم")),
    ],
)
def test_urdu_grammar_matches(text, kind, extra):
    m = instant.match(text, platform="windows")
    assert m is not None and m.kind == kind, text
    for k, v in extra.items():
        assert getattr(m, k) == v, text


@pytest.mark.parametrize(
    "text, mac, other",
    [
        ("zoom barhao", ("cmd", "="), ("control", "=")),
        ("zoom kam karo", ("cmd", "-"), ("control", "-")),
        ("زوم بڑھاؤ", ("cmd", "="), ("control", "=")),
        ("undo karo", ("cmd", "z"), ("control", "z")),
        ("انڈو کرو", ("cmd", "z"), ("control", "z")),
    ],
)
def test_urdu_global_shortcuts_per_platform(text, mac, other):
    assert instant.match(text, platform="macos").keys == mac
    assert instant.match(text, platform="windows").keys == other
    assert instant.match(text, platform="linux").keys == other


@pytest.mark.parametrize(
    "text, mac, other",
    [
        ("is page par dhundo", ("cmd", "f"), ("control", "f")),
        ("اس صفحے پر تلاش کرو", ("cmd", "f"), ("control", "f")),
        ("wapas jao", ("cmd", "["), ("alt", "left")),
        ("واپس جاؤ", ("cmd", "["), ("alt", "left")),
        ("aage jao", ("cmd", "]"), ("alt", "right")),
        ("page refresh karo", ("cmd", "r"), ("control", "r")),
        ("naya tab kholo", ("cmd", "t"), ("control", "t")),
        ("نیا ٹیب کھولو", ("cmd", "t"), ("control", "t")),
    ],
)
def test_urdu_browser_shortcuts_only_in_a_browser(text, mac, other):
    assert instant.match(text, platform="macos", app="Safari").keys == mac
    assert instant.match(text, platform="windows", app="chrome.exe").keys == other
    # Outside a browser (or app unknown) the phrase goes to the model, and
    # "naya tab kholo" must not fall through to opening an app of that name.
    assert instant.match(text, platform="macos", app="Mail") is None
    assert instant.match(text, platform="windows") is None


def test_urdu_repeat_only_within_15_s_of_a_scroll():
    last = (100.0, 0, 360)
    again = instant.match("dobara", last_scroll=last, now=105.0)
    assert again.kind == "repeat" and again.scale == 1.0
    more = instant.match("thoda aur", last_scroll=last, now=105.0)
    assert more.kind == "repeat" and more.scale == 0.5
    assert instant.match("دوبارہ", last_scroll=last, now=105.0).kind == "repeat"
    assert instant.match("dobara", last_scroll=last, now=130.0) is None
    assert instant.match("dobara") is None


@pytest.mark.parametrize(
    "text",
    [
        "wapas inbox par jao",  # a place to go back to: the model decides
        "neeche scroll karo aur buy par click karo",  # two tasks
        "agla tab kholo aur gmail kholo",
        "likho a reply to Anna",  # a task, not literal text
        "kholo",  # nothing to open
        "naya tab gmail ke sath kholo",
        '"undo karo"',  # quoted: words to act on, never a shortcut
    ],
)
def test_ambiguous_or_longer_urdu_requests_go_to_the_model(text):
    assert instant.match(text, platform="windows", app="Google Chrome") is None
