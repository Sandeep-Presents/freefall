"""Hindi (Devanagari) and Hinglish instant commands: exact phrases only,
mirroring the English/Spanish grammar, matched with no model or network.
Anything longer or ambiguous still goes to the model."""

import pytest

from freefall import instant

NOW = 1000.0
LAST = (NOW - 5, 0, 360)  # a scroll 5 s ago, inside the repeat window


def match(text, **kw):
    kw.setdefault("platform", "windows")
    kw.setdefault("app", "chrome.exe")
    return instant.match(text, **kw)


@pytest.mark.parametrize(
    "text, dy",
    [
        ("neeche scroll karo", 360),
        ("niche scroll karo", 360),  # spelling variant
        ("upar scroll karo", -360),
        ("नीचे स्क्रॉल करो", 360),
        ("ऊपर स्क्रॉल करो", -360),
    ],
)
def test_hindi_scroll(text, dy):
    intent = match(text)
    assert intent is not None and intent.kind == "scroll" and intent.dy == dy


@pytest.mark.parametrize(
    "text, pages",
    [
        ("ek page neeche", 1.0),
        ("ek page upar", -1.0),
        ("neeche page", 1.0),
        ("एक पेज नीचे", 1.0),
        ("एक पेज ऊपर", -1.0),
    ],
)
def test_hindi_page_scroll(text, pages):
    intent = match(text)
    assert intent is not None and intent.kind == "scroll" and intent.pages == pages


@pytest.mark.parametrize(
    "text, keys",
    [
        ("agla tab", ("control", "tab")),
        ("pichla tab", ("control", "shift", "tab")),
        ("अगला टैब", ("control", "tab")),
        ("पिछला टैब", ("control", "shift", "tab")),
        ("zoom badhao", ("control", "=")),
        ("zoom barhao", ("control", "=")),  # spelling variant
        ("zoom kam karo", ("control", "-")),
        ("ज़ूम बढ़ाओ", ("control", "=")),
        ("ज़ूम कम करो", ("control", "-")),
    ],
)
def test_hindi_tab_and_zoom(text, keys):
    intent = match(text)
    assert intent is not None and intent.kind == "press" and intent.keys == keys


def test_hindi_zoom_uses_cmd_on_macos():
    assert match("zoom badhao", platform="macos", app="Safari").keys == ("cmd", "=")


@pytest.mark.parametrize(
    "text, keys",
    [
        ("is page par dhundho", ("control", "f")),
        ("is page par dhundo", ("control", "f")),  # spelling variant
        ("इस पेज पर ढूंढो", ("control", "f")),
        ("wapas jao", ("alt", "left")),
        ("पीछे जाओ", ("alt", "left")),
        ("aage jao", ("alt", "right")),
        ("आगे जाओ", ("alt", "right")),
        ("page refresh karo", ("control", "r")),
        ("refresh karo", ("control", "r")),
        ("रिफ्रेश करो", ("control", "r")),
        ("naya tab kholo", ("control", "t")),
        ("नया टैब खोलो", ("control", "t")),
        ("undo karo", ("control", "z")),
        ("पूर्ववत करो", ("control", "z")),
    ],
)
def test_hindi_shortcuts(text, keys):
    intent = match(text)
    assert intent is not None and intent.kind == "press" and intent.keys == keys


@pytest.mark.parametrize(
    "text",
    [
        "wapas jao",
        "aage jao",
        "naya tab kholo",
        "page refresh karo",
        "refresh karo",
        "is page par dhundho",
        "पीछे जाओ",
        "आगे जाओ",
        "नया टैब खोलो",
        "रिफ्रेश करो",
        "इस पेज पर ढूंढो",
    ],
)
def test_hindi_browser_shortcuts_need_a_known_browser(text):
    # Same rule as English/Spanish: outside a browser they go to the model
    # and never fall through to another reading ("naya tab kholo" is not
    # `open "naya tab"`).
    assert match(text, app="Code") is None
    assert match(text, app=None) is None


def test_hindi_undo_is_global():
    assert match("undo karo", app="Code").keys == ("control", "z")


@pytest.mark.parametrize(
    "text, button, count",
    [
        ("click karo", "left", 1),
        ("double click karo", "left", 2),
        ("right click karo", "right", 1),
        ("क्लिक करो", "left", 1),
        ("डबल क्लिक करो", "left", 2),
        ("राइट क्लिक करो", "right", 1),
    ],
)
def test_hindi_click(text, button, count):
    intent = match(text)
    assert intent is not None and intent.kind == "click"
    assert intent.button == button and intent.count == count


@pytest.mark.parametrize(
    "text, scale",
    [("dobara", 1.0), ("दोबारा", 1.0), ("thoda aur", 0.5), ("थोड़ा और", 0.5)],
)
def test_hindi_repeat_after_scroll(text, scale):
    intent = match(text, last_scroll=LAST, now=NOW)
    assert intent is not None and intent.kind == "repeat" and intent.scale == scale
    # No recent scroll: the model decides.
    assert match(text) is None


@pytest.mark.parametrize(
    "text, name",
    [("chrome kholo", "chrome"), ("vs code kholo", "vs code"), ("chrome खोलो", "chrome")],
)
def test_hindi_open_word_order(text, name):
    intent = match(text)
    assert intent is not None and intent.kind == "open" and intent.text == name


@pytest.mark.parametrize(
    "text, body",
    [("likho hello", "hello"), ("लिखो hello", "hello"), ('likho "kal milte hain"', "kal milte hain")],
)
def test_hindi_type(text, body):
    intent = match(text)
    assert intent is not None and intent.kind == "type" and intent.text == body


@pytest.mark.parametrize(
    "text",
    [
        "neeche scroll karo aur buy par click karo",  # two tasks: the model
        "wapas inbox par jao",  # a destination: the model
        "chrome kholo aur gmail check karo",
        "नीचे स्क्रॉल करो और सबमिट पर क्लिक करो",  # two tasks in Devanagari
        "वापस इनबॉक्स पर जाओ",  # a destination in Devanagari
        "likho a reply to Anna",  # reads like a task, unquoted
        "neeche",  # a bare direction means nothing alone
        "kholo",  # nothing to open
        '"undo karo"',  # quoted: words to act on, never a shortcut
    ],
)
def test_ambiguous_hindi_goes_to_the_model(text):
    assert match(text) is None


@pytest.mark.parametrize(
    "text",
    [
        '"undo karo"',
        '"naya tab kholo"',
        '"wapas jao"',
        '"page refresh karo"',
        '"is page par dhundho"',
        '"पूर्ववत करो"',
        '"नया टैब खोलो"',
        '"पीछे जाओ"',
        '"इस पेज पर ढूंढो"',
    ],
)
def test_quoted_hindi_shortcut_words_return_no_match(text):
    assert match(text) is None


@pytest.mark.parametrize(
    "text, dy",
    [
        ("scroll karo neeche", 360),  # reverse word order
        ("scroll karo upar", -360),
        ("स्क्रॉल करो नीचे", 360),
        ("do baar neeche scroll karo", 240),  # Hindi numbers
        ("teen baar upar scroll karo", -360),
        ("thoda neeche", 120),  # small scroll, one notch
        ("thoda upar", -120),
        ("थोड़ा नीचे", 120),
        ("zara neeche scroll karo", 360),  # polite prefix
        ("कृपया नीचे स्क्रॉल करो", 360),
    ],
)
def test_hindi_scroll_variants(text, dy):
    intent = match(text)
    assert intent is not None and intent.kind == "scroll" and intent.dy == dy


@pytest.mark.parametrize(
    "text, pages",
    [
        ("do page neeche", 2.0),
        ("teen page upar", -3.0),
        ("aadha page neeche", 0.5),
        ("aadha page upar", -0.5),
        ("आधा पेज नीचे", 0.5),
    ],
)
def test_hindi_page_numbers_and_half(text, pages):
    intent = match(text)
    assert intent is not None and intent.kind == "scroll" and intent.pages == pages


def test_hindi_open_khol_do():
    intent = match("chrome khol do")
    assert intent is not None and intent.kind == "open" and intent.text == "chrome"
