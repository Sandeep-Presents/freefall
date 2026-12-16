"""Tamil and Tanglish instant commands: each exact phrase gives the same intent
as the English phrase it means, under the same browser-only, repeat and
safety-gate rules. Anything else still goes to the model. No TCP, model or
real input."""

import asyncio
import unicodedata

import pytest

from brain_host import as_brain_host

from freefall import instant, instant_ta
from freefall.commands import parse_line
from freefall.safety.gate import SafetyGate

CHROME = "Google Chrome"

# (Tamil or Tanglish request, English phrase it means)
PHRASES = [
    # scroll
    ("கீழே ஸ்க்ரோல் பண்ணு", "scroll down"),
    ("கீழே ஸ்க்ரோல் செய்", "scroll down"),
    ("keela scroll pannu", "scroll down"),
    ("Kizhe scroll pannunga", "scroll down"),
    ("scroll down pannu", "scroll down"),
    ("மேலே ஸ்க்ரோல் பண்ணு", "scroll up"),
    ("mela scroll pannu", "scroll up"),
    ("mele scroll", "scroll up"),
    ("konjam keela scroll pannu", "scroll down a little"),
    ("கொஞ்சம் மேலே ஸ்க்ரோல் பண்ணு", "scroll up a little"),
    # pages
    ("adutha page", "next page"),
    ("அடுத்த பக்கம்", "next page"),
    ("munthaya page", "page up"),
    # browser shortcuts
    ("pinnadi po", "go back"),
    ("பின்னாடி போ", "go back"),
    ("back po", "go back"),
    ("munnadi po", "go forward"),
    ("முன்னாடி போ", "go forward"),
    ("reload pannu", "reload"),
    ("refresh pannunga", "reload"),
    ("ரீலோட் பண்ணு", "reload"),
    ("pudhu tab", "new tab"),
    ("puthu tab open pannu", "new tab"),
    ("புது டேப் திற", "new tab"),
    ("indha page la thedu", "find on this page"),
    ("இந்த பக்கத்தில் தேடு", "find on this page"),
    # global
    ("undo pannu", "undo"),
    ("அன்டூ பண்ணு", "undo"),
    ("செயல்தவிர்", "undo"),
    ("adutha tab", "next tab"),
    ("அடுத்த டேப்க்கு போ", "next tab"),
    ("munthaya tab", "previous tab"),
    ("zoom in pannu", "zoom in"),
    ("பெரிதாக்கு", "zoom in"),
    ("zoom out pannu", "zoom out"),
    ("சிறிதாக்கு", "zoom out"),
    # click
    ("click pannu", "click"),
    ("inga click pannu", "click"),
    ("இங்கே கிளிக் பண்ணு", "click"),
    ("double click pannu", "double click"),
    ("டபுள் கிளிக் பண்ணு", "double click"),
    ("rendu thadava click pannu", "double click"),
    ("right click pannu", "right click"),
    ("ரைட் கிளிக் பண்ணு", "right click"),
]


@pytest.mark.parametrize("platform", ["macos", "windows", "linux"])
@pytest.mark.parametrize("tamil,english", PHRASES)
def test_a_tamil_phrase_gives_the_intent_its_english_phrase_gives(tamil, english, platform):
    want = instant.match(english, platform=platform, app=CHROME)
    assert want is not None, english
    assert instant.match(tamil, platform=platform, app=CHROME) == want


@pytest.mark.parametrize("tamil", ["pinnadi po", "munnadi po", "reload pannu", "pudhu tab", "indha page la thedu"])
@pytest.mark.parametrize("app", ["Xcode", "Mail", None])
def test_browser_only_shortcuts_stay_browser_only(tamil, app):
    """cmd+r is Run in Xcode and Reply in Mail: off a browser the phrase goes to the model."""
    assert instant.match(tamil, platform="macos", app=app) is None
    assert instant.match(tamil, platform="macos", app=CHROME) is not None


def test_undo_and_zoom_are_global_as_in_english():
    assert instant.match("undo pannu", platform="macos", app="Xcode") == instant.Intent("press", keys=("cmd", "z"))
    assert instant.match("zoom in pannu", platform="linux", app=None) == instant.Intent("press", keys=("control", "="))


def test_repeat_phrases_need_a_scroll_in_the_last_15_seconds():
    last = (100.0, 0, 360)
    assert instant.match("marupadiyum", last_scroll=last, now=105.0) == instant.Intent("repeat", dx=0, dy=360)
    assert instant.match("innum konjam", last_scroll=last, now=105.0) == instant.Intent(
        "repeat", dx=0, dy=360, scale=0.5
    )
    assert instant.match("மறுபடியும்", last_scroll=last, now=130.0) is None  # too late
    assert instant.match("marupadiyum") is None  # no scroll before it


@pytest.mark.parametrize(
    "text",
    [
        "keela scroll panni mail open pannu",  # two steps: a task for the model
        "pinnadi po and reload pannu",
        "Anna ku reply pannu",
        "click pannu send button",
        "pudhu tab la gmail open pannu",
        "keela",
        "pannu",
        "tab",
        "இந்த பக்கம்",
        "",
    ],
)
def test_anything_longer_or_different_goes_to_the_model(text):
    assert instant.match(text, platform="macos", app=CHROME) is None


@pytest.mark.parametrize(
    "text",
    ["scroll down", "go back", "undo", "click", "double click", "next page", "zoom in", "new tab", "again"],
)
def test_english_is_unchanged(text):
    """English matches first; the Tamil table is only a fallback."""
    assert instant_ta.to_english(text) in (None, text)
    last = (0.0, 0, 120)
    assert instant.match(text, platform="macos", app=CHROME, last_scroll=last, now=1.0) is not None


def test_normalization_spacing_case_punctuation_and_nfc():
    assert instant_ta.to_english("  KEELA \t scroll  PANNU! ") == "scroll down"
    assert instant_ta.to_english("pinnadi po.") == "go back"
    decomposed = unicodedata.normalize("NFD", "கீழே ஸ்க்ரோல் பண்ணு")
    assert instant_ta.to_english(decomposed) == "scroll down"
    assert instant.match("please keela scroll pannu", platform="macos") == instant.match("scroll down")


def test_quoted_text_is_never_a_shortcut():
    assert instant.match('type "undo pannu"', platform="macos") == instant.Intent("type", text="undo pannu")


@pytest.mark.parametrize("platform", ["macos", "windows", "linux"])
def test_every_tamil_line_gets_the_gate_verdict_a_model_line_gets(monkeypatch, platform):
    as_brain_host(monkeypatch, platform)
    gate = SafetyGate(platform=platform)
    for tamil, english in PHRASES:
        if english in ("click", "double click", "right click"):
            pointer = (320, 200)
        else:
            pointer = None
        mine = instant.plan(instant.match(tamil, platform=platform, app=CHROME), 640, 400, pointer)
        theirs = instant.plan(instant.match(english, platform=platform, app=CHROME), 640, 400, pointer)
        assert mine == theirs, tamil
        for line in mine:
            cmd = parse_line(line, width=640, height=400)
            want = asyncio.run(gate.check(cmd)).action
            assert want != "deny", line


# Counts, verb-last open / press / type, and speech-to-text spellings.
MORE = [
    ("3 thadava keela scroll pannu", "scroll down 3"),
    ("keela 5 thadava scroll", "scroll down 5"),
    ("மூணு தடவை கீழே ஸ்க்ரோல் பண்ணு", "scroll down 3"),
    ("rendu murai mela scroll pannunga", "scroll up 2"),
    ("pathu vaati keela scroll", "scroll down 10"),
    ("rendu page keela", "scroll down 2 pages"),
    ("oru page mela scroll pannu", "scroll up 1 pages"),
    ("ரெண்டு பக்கம் கீழே", "scroll down 2 pages"),
    ("ara page keela", "scroll down half a page"),
    ("அரை பக்கம் மேலே ஸ்க்ரோல்", "scroll up half a page"),
    ("ஸ்க்ரால் down", "scroll down"),
    ("chrome open pannu", "open chrome"),
    ("Safari-a thira", "open Safari"),
    ("VS Code open pannunga", "open VS Code"),
    ("Notes-ai திற", "open Notes"),
    ("gmail.com open pannu", "open gmail.com"),
    ("enter press pannu", "press enter"),
    ("escape key azhuthu", "press escape"),
    ("cmd+s அமுக்கு", "press cmd+s"),
    ('"vanakkam" nu type pannu', 'type "vanakkam"'),
    ("“hello world” type pannu", "type “hello world”"),
    ('"நன்றி" டைப் பண்ணு', 'type "நன்றி"'),
]


@pytest.mark.parametrize("tamil,english", MORE)
def test_counts_and_verb_last_commands_give_the_english_intent(tamil, english):
    assert instant_ta.to_english(tamil) == english
    want = instant.match(english, platform="macos", app=CHROME)
    assert want is not None, english
    assert instant.match(tamil, platform="macos", app=CHROME) == want


@pytest.mark.parametrize(
    "text",
    [
        "40 thadava keela scroll",  # over the English limit of 30 notches
        "pathinonnu page keela",  # not a number word here
        "chrome-la open pannu",  # "in Chrome": a place, not an app to open
        "mail-ku open pannu",
        "keela scroll panni mail open pannu",
        "mail check panni reply open pannu",
        "tab open pannu",
        "blah press pannu",  # the key parser refuses it
        "vanakkam type pannu",  # unquoted: never a guess at what to type
        'type pannu "x" and send',
    ],
)
def test_verb_last_requests_the_grammar_refuses_go_to_the_model(text):
    assert instant.match(text, platform="macos", app=CHROME) is None


def test_open_keeps_the_app_name_as_spoken():
    assert instant.match("Visual Studio Code open pannu", platform="macos") == instant.Intent(
        "open", text="Visual Studio Code"
    )


def test_new_tab_outside_a_browser_is_not_an_app_called_pudhu_tab():
    assert instant.match("pudhu tab open pannu", platform="macos", app="Xcode") is None


@pytest.mark.parametrize("platform", ["macos", "windows", "linux"])
def test_every_new_line_gets_the_gate_verdict_a_model_line_gets(monkeypatch, platform):
    as_brain_host(monkeypatch, platform)
    gate = SafetyGate(platform=platform)
    for tamil, english in MORE:
        mine = instant.plan(instant.match(tamil, platform=platform, app=CHROME), 640, 400)
        theirs = instant.plan(instant.match(english, platform=platform, app=CHROME), 640, 400)
        assert mine == theirs, tamil
        for line in mine:
            mine_v = asyncio.run(gate.check(parse_line(line, width=640, height=400))).action
            assert mine_v != "deny", line


# Speech-to-text "code-mix" output (for example Sarvam's codemix mode, #1012):
# Tamil words in Tamil script, English loanwords in Latin letters.
CODEMIX = [
    ("கீழே scroll பண்ணு", "scroll down"),
    ("மேலே scroll பண்ணுங்க", "scroll up"),
    ("3 தடவை கீழே scroll பண்ணு", "scroll down 3"),
    ("ரெண்டு page கீழே", "scroll down 2 pages"),
    ("அரை page மேலே", "scroll up half a page"),
    ("கொஞ்சம் கீழே scroll பண்ணு", "scroll down a little"),
    ("அடுத்த page", "next page"),
    ("அடுத்த tab", "next tab"),
    ("முந்தைய tab", "previous tab"),
    ("புது tab", "new tab"),
    ("புது tab open பண்ணு", "new tab"),
    ("back போ", "go back"),
    ("forward போங்க", "go forward"),
    ("reload பண்ணு", "reload"),
    ("இந்த page-ல தேடு", "find on this page"),
    ("இந்த pageல தேடு", "find on this page"),
    ("undo பண்ணு", "undo"),
    ("zoom in பண்ணு", "zoom in"),
    ("இங்க click பண்ணு", "click"),
    ("double click பண்ணு", "double click"),
    ("right click பண்ணு", "right click"),
    ("chrome open பண்ணு", "open chrome"),
    ("Chrome-ஐ open பண்ணு", "open Chrome"),
    ("Safari-ய திற", "open Safari"),
    ("enter press பண்ணு", "press enter"),
    ("escape key அழுத்து", "press escape"),
    ('"vanakkam" னு type பண்ணு', 'type "vanakkam"'),
]


@pytest.mark.parametrize("tamil,english", CODEMIX)
def test_codemix_speech_to_text_output_gives_the_english_intent(tamil, english):
    assert instant_ta.to_english(tamil) == english
    want = instant.match(english, platform="macos", app=CHROME)
    assert want is not None, english
    assert instant.match(tamil, platform="macos", app=CHROME) == want


@pytest.mark.parametrize("text", ["Chrome-ல open பண்ணு", "mail-க்கு open பண்ணு", "கீழே scroll பண்ணி mail open பண்ணு"])
def test_codemix_places_and_multi_step_requests_go_to_the_model(text):
    assert instant.match(text, platform="macos", app=CHROME) is None


def test_codemix_repeat_phrases_keep_the_repeat_window():
    last = (10.0, 0, 360)
    assert instant.match("மறுபடியும்", last_scroll=last, now=12.0) == instant.Intent("repeat", dx=0, dy=360)
    assert instant.match("இன்னும் கொஞ்சம்", last_scroll=last, now=12.0) == instant.Intent("repeat", dx=0, dy=360, scale=0.5)


# Tamil speech-to-text (Chrome ta-IN, Sarvam) writes English loanwords, key
# names and app names in Tamil script. Found by trying the phrases by voice.
TAMIL_SCRIPT_LOANWORDS = [
    ("புது டேப் ஓபன் பண்ணு", "new tab"),
    ("புது டேப் ஓப்பன் பண்ணு", "new tab"),
    ("புதிய டேப் ஓபன் பண்ணு", "new tab"),
    ("new tab open pannu", "new tab"),
    ("அடுத்த டேப் போ", "next tab"),
    ("அடுத்த டேப்புக்கு போ", "next tab"),
    ("adutha tab ku po", "next tab"),
    ("adutha tabukku po", "next tab"),
    ("aduthu tab", "next tab"),
    ("next tab po", "next tab"),
    ("முந்தைய டேப்புக்கு போ", "previous tab"),
    ("பேக் போ", "go back"),
    ("ஜூம் இன் பண்ணு", "zoom in"),
    ("ஜூம் அவுட் பண்ணு", "zoom out"),
    ("ஸ்க்ரோல் டவுன் பண்ணு", "scroll down"),
    ("ஸ்க்ரோல் அப் பண்ணு", "scroll up"),
    ("என்டர் பிரஸ் பண்ணு", "press enter"),
    ("எஸ்கேப் அழுத்து", "press escape"),
    ("chrome ஓபன் பண்ணு", "open chrome"),
    ("குரோம் ஓபன் பண்ணு", "open Chrome"),
    ("சஃபாரி-ய திற", "open Safari"),
    ("யூடியூப் ஓபன் பண்ணு", "open youtube.com"),
]


@pytest.mark.parametrize("tamil,english", TAMIL_SCRIPT_LOANWORDS)
def test_tamil_script_loanwords_give_the_english_intent(tamil, english):
    assert instant_ta.to_english(tamil) == english
    want = instant.match(english, platform="macos", app=CHROME)
    assert want is not None, english
    assert instant.match(tamil, platform="macos", app=CHROME) == want


@pytest.mark.parametrize("text", ["குரோம்ல ஓபன் பண்ணு", "குரோம்-ல ஓபன் பண்ணு", "புது டேப் ஓபன் பண்ணி mail அனுப்பு"])
def test_tamil_script_places_and_multi_step_requests_go_to_the_model(text):
    assert instant.match(text, platform="macos", app=CHROME) is None
