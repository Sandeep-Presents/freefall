"""Hindi (Devanagari) and Hinglish instant commands (#1004): the same command
set as the English grammar, matched before any model call. No TCP, model,
key or real input."""

import pytest

from freefall import instant

MAC = {
    "find": ("cmd", "f"),
    "back": ("cmd", "["),
    "forward": ("cmd", "]"),
    "reload": ("cmd", "r"),
    "new_tab": ("cmd", "t"),
    "undo": ("cmd", "z"),
}
OTHER = {
    "find": ("control", "f"),
    "back": ("alt", "left"),
    "forward": ("alt", "right"),
    "reload": ("control", "r"),
    "new_tab": ("control", "t"),
    "undo": ("control", "z"),
}

SHORTCUT_PHRASES = [
    ("is page par dhundho", "find"),
    ("Is Page Par Dhoondo", "find"),
    ("इस पेज पर ढूंढो", "find"),
    ("wapas jao", "back"),
    ("Wapas Jao", "back"),
    ("वापस जाओ", "back"),
    ("aage jao", "forward"),
    ("आगे जाओ", "forward"),
    ("page refresh karo", "reload"),
    ("पेज रिफ्रेश करो", "reload"),
    ("naya tab kholo", "new_tab"),
    ("Naya Tab Kholo", "new_tab"),
    ("नया टैब खोलो", "new_tab"),
    ("undo karo", "undo"),
    ("Undo Karo", "undo"),
    ("अनडू करो", "undo"),
]


@pytest.mark.parametrize("text, name", SHORTCUT_PHRASES)
def test_hindi_shortcut_phrases_map_to_one_chord_per_platform(text, name):
    # In a browser (all but undo match only there).
    mac = instant.match(text, platform="macos", app="Safari")
    win = instant.match(text, platform="windows", app="chrome.exe")
    assert mac is not None and mac.kind == "press" and mac.keys == MAC[name], text
    assert win is not None and win.kind == "press" and win.keys == OTHER[name], text
    assert instant.match(text, platform="linux", app="Firefox").keys == OTHER[name]


@pytest.mark.parametrize("text", ["is page par dhundho", "wapas jao", "naya tab kholo"])
def test_hindi_browser_only_phrases_stay_silent_outside_a_browser(text):
    assert instant.match(text, platform="windows", app="notepad.exe") is None
    assert instant.match(text, platform="windows", app=None) is None


def test_hindi_undo_runs_anywhere_like_the_english_one():
    assert instant.match("undo karo", app=None).keys == ("control", "z")


@pytest.mark.parametrize(
    "text, kind, extra",
    [
        ("neeche scroll karo", "scroll", dict(dy=360)),
        ("Niche Scroll Karo", "scroll", dict(dy=360)),
        ("upar scroll karo", "scroll", dict(dy=-360)),
        ("Oopar Scroll Karo", "scroll", dict(dy=-360)),
        ("नीचे स्क्रॉल करो", "scroll", dict(dy=360)),
        ("ऊपर स्क्रॉल करो", "scroll", dict(dy=-360)),
        ("ek page neeche", "scroll", dict(pages=1.0)),
        ("ek page upar", "scroll", dict(pages=-1.0)),
        ("एक पेज नीचे", "scroll", dict(pages=1.0)),
        ("agla tab", "press", dict(keys=("control", "tab"))),
        ("pichla tab", "press", dict(keys=("control", "shift", "tab"))),
        ("अगला टैब", "press", dict(keys=("control", "tab"))),
        ("पिछला टैब", "press", dict(keys=("control", "shift", "tab"))),
        ("zoom badhao", "press", dict(keys=("cmd", "="))),
        ("zoom kam karo", "press", dict(keys=("cmd", "-"))),
        ("click karo", "click", dict(count=1, button="left")),
        ("double click karo", "click", dict(count=2)),
        ("right click karo", "click", dict(button="right")),
        ("क्लिक करो", "click", dict(count=1, button="left")),
        ("chrome kholo", "open", dict(text="chrome")),
        ("Chrome Kholo", "open", dict(text="Chrome")),
        ("likho namaste", "type", dict(text="namaste")),
        ("likho hello world", "type", dict(text="hello world")),
    ],
)
def test_hindi_grammar_matches(text, kind, extra):
    m = instant.match(text, platform="macos")
    assert m is not None and m.kind == kind
    for k, v in extra.items():
        assert getattr(m, k) == v


def test_hindi_zoom_uses_ctrl_off_macos():
    assert instant.match("zoom badhao", platform="windows").keys == ("control", "=")
    assert instant.match("zoom kam karo", platform="windows").keys == ("control", "-")


def test_hindi_repeat_needs_a_recent_scroll():
    last = (100.0, 0, 360)
    again = instant.match("dobara", last_scroll=last, now=114.9)
    assert again.kind == "repeat" and again.scale == 1.0
    more = instant.match("thoda aur", last_scroll=last, now=101)
    assert more.kind == "repeat" and more.scale == 0.5
    assert instant.match("दोबारा", last_scroll=last, now=101).kind == "repeat"
    assert instant.match("dobara", last_scroll=last, now=200) is None
    assert instant.match("dobara") is None  # no scroll yet, like "again"


@pytest.mark.parametrize(
    "text",
    [
        "kholo",  # no app named
        "likho",  # no text given
        "scroll karo",  # no direction
        "neeche jao",  # not a command
        "chrome kholo aur type hello",  # multi-part requests go to the model
        "neeche scroll karo aur click karo",
        "likho a reply to Anna",  # reads like a task, like "type a reply to Anna"
        "likho namaste, kaise ho",  # punctuation: quote it to type it, like English
        "wapas jao aur tab band karo",
        "undo karo please abhi",  # trailing words beyond a polite please
    ],
)
def test_hindi_lookalikes_and_longer_requests_go_to_the_model(text):
    assert instant.match(text) is None
