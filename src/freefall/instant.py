"""Instant commands: a small English grammar matched before any model call.

    open <app or folder>       -> open "<name>"
    scroll up|down [N]         -> scroll X Y 0 DY   (N notches of 3 lines, default 3)
    scroll down a [full] page | page down | scroll up 2 pages | half a page
                               -> scroll X Y 0 DY   (a page is 85% of the frame height)
    next tab | previous tab    -> press control+tab | press control+shift+tab
    zoom in | zoom out         -> press cmd+= | press cmd+-   (ctrl on Windows and Linux)
    find | open the find bar | go back | go forward | reload | new tab | undo
    (and Spanish: buscar en esta página, atrás, adelante, recargar, nueva pestaña, deshacer)
    (and Korean, exact phrases after spacing and polite endings are normalized:
     스크롤 아래로, 뒤로, 앞으로, 새로고침, 새 탭, 탭 닫기, 실행 취소, 복사, 붙여넣기)
                               -> press cmd+f | cmd+[ | cmd+] | cmd+r | cmd+t | cmd+z
                                  (ctrl+f, alt+left, alt+right, ctrl+r, ctrl+t, ctrl+z off macOS)
                                  all but undo (and copy, paste) only in a known browser (is_browser)
    press <key chord>          -> press <chord>
    click | double click | right click   -> at the pointer
    type <text>                -> type "<text>"
    again | a little more      -> within 15 s of a scroll: the same scroll
                                  (a little more: half of it)
    another page | one more page -> the same scroll again within 15 s, else one page down

A match becomes ordinary command lines. The session runs them through the
safety gate and its mode (dry-run, background, drive) exactly like lines a
model wrote. Anything else, including a phrase that only looks like one of
these ("open the settings and turn on dark mode", "type a reply to Anna"),
returns None and goes to the model as before. No model, network or key is
needed for a match.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from .act.keys import parse_combo
from .platforms import resolve_platform
from .commands import MAX_TYPE_CHARS, quote
from .commands import MAX_OPEN_CHARS as MAX_LINK_CHARS
from .open_links import instant_link, link_error

REPEAT_WINDOW_S = 15.0
NOTCH_PX = 120  # one scroll notch: 3 lines of 40 px in screenshot space
DEFAULT_NOTCHES = 3
MAX_NOTCHES = 30
MAX_OPEN_CHARS = 60
PAGE_FRACTION = 0.85  # a page: this much of the frame height, so a little context stays
MAX_PAGES = 10

# Words that make a phrase a task for the model rather than an instant command.
_TASKY = re.compile(
    r"\b(and|then|in|into|on|onto|to|with|for|from|at|about|after|before|until|so|that|which|if)\b|[,;:!?]", re.I
)
_ARTICLE = re.compile(r"^(a|an|the|my|some|this|that|new)\b", re.I)
_OPEN_NAME = re.compile(r"^[\w .'&+~/-]+$")
_POLITE = re.compile(r"^(?:please\s+|hey\s+freefall[,\s]+|freefall[,\s]+|can you\s+|could you\s+)+", re.I)
# For trailing words (also app, folder and key below), match only the last
# separator and strip the rest. On a miss, \s+ retries at every space in a run.
_PLEASE_SUFFIX = re.compile(r"\splease[.!]*$", re.I)
_SCROLL = re.compile(
    r"^scroll\s+(up|down)(?:\s+(?:by\s+)?(\d{1,3})(?:\s+(?:times|notches|steps|lines))?|\s+(a\s+(?:little\s+)?bit|a\s+little|a\s+lot|more))?$",
    re.I,
)
_NUM = {"a": 1, "one": 1, "1": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_PAGE_SCROLL = re.compile(
    r"^(?:scroll|go|move)\s+(up|down)\s+(?:by\s+)?"
    r"(?:(half)\s+(?:a\s+|of\s+a\s+)?|(a|one|two|three|four|five|\d{1,2})\s+(?:full\s+|whole\s+|entire\s+)?)"
    r"(?:page|screen)s?$",
    re.I,
)
_PAGE_KEY = re.compile(r"^page\s+(up|down)$", re.I)
_ANOTHER_PAGE = re.compile(r"^(?:another|one\s+more|next)\s+(?:full\s+)?(?:page|screen)$|^another(?:\s+one)?$", re.I)
_TAB = re.compile(r"^(?:(?:go|switch)\s+to\s+)?(?:the\s+)?(next|previous|prev)\s+tab$", re.I)
_ZOOM = re.compile(r"^zoom\s+(in|out)$", re.I)
_CLICK = re.compile(r"^(?:(double|right)[\s-]+)?click(?:\s+(?:here|there|it|that))?$", re.I)
# Common app shortcuts, English and Spanish, by exact phrasing only: anything
# longer ("find Jev on this page", "go back to the inbox") goes to the model.
# Each is one key chord, so nothing is typed and no text field is involved.
_SHORTCUT_PHRASES = {
    "find": (
        r"find|find\s+(?:on|in)\s+(?:this\s+|the\s+)?page|(?:open|show)\s+(?:the\s+)?find(?:\s+bar)?"
        r"|search\s+(?:on\s+)?(?:this|the)\s+page"
        r"|abr[ea]\s+(?:la\s+)?barra\s+de\s+b[uú]squeda|buscar\s+en\s+(?:la|esta)\s+p[aá]gina"
    ),
    "back": r"(?:go\s+)?back|go\s+back\s+a\s+page|(?:ir\s+)?atr[aá]s|vuelve\s+atr[aá]s|volver(?:\s+atr[aá]s)?|regresar",
    "forward": r"go\s+forward|(?:ir\s+)?adelante|avanzar",  # a bare "forward" could mean an email
    "reload": (
        r"(?:reload|refresh)(?:\s+(?:the|this)\s+page)?"
        r"|(?:recarga|recargar|actualiza|actualizar)(?:\s+(?:la|esta)\s+p[aá]gina)?"
    ),
    "new_tab": r"(?:open\s+)?(?:a\s+)?new\s+tab|(?:abr[ea]\s+)?(?:una\s+)?nueva\s+pesta[nñ]a",
    "undo": r"undo(?:\s+(?:that|it|this))?|deshac(?:er|e)(?:\s+eso)?",
}
_SHORTCUT = re.compile("^(?:" + "|".join(f"(?P<{name}>{rx})" for name, rx in _SHORTCUT_PHRASES.items()) + ")$", re.I)
# These keys mean something else outside a browser: cmd+r is Run in Xcode and
# Reply in Mail, cmd+[ outdents in code editors, cmd+t opens the Fonts panel
# in Mail, cmd+f finds in the source, not on a page. They run locally only
# when the app input goes to is a known browser; anywhere else (or when the
# brain does not know the app) the phrase goes to the model. Undo is global.
BROWSER_ONLY = frozenset({"find", "back", "forward", "reload", "new_tab", "close_tab"})
# Browser app names as the clients report them (macOS localizedName, the
# Windows and Linux target's name), lowercased, without ".exe".
_BROWSER_NAMES = frozenset(
    {
        "chrome",
        "msedge",
        "edge",
        "arc",
        "orion",
        "zen",
        "zen browser",
        "duckduckgo",
        "librewolf",
        "waterfox",
        "floorp",
        "vivaldi",
        "sigmaos",
        "dia",
        "comet",
        "thorium",
        "yandex",
        "whale",
        "naver whale",
        "epiphany",
        "gnome web",
        "konqueror",
    }
)
# Families with channels and editions: "Google Chrome Canary", "Firefox
# Developer Edition", "Safari Technology Preview", "Microsoft Edge Beta".
_BROWSER_FAMILY = re.compile(
    r"^(?:google\s+chrome|chromium|microsoft\s+edge|mozilla\s+firefox|firefox|safari|brave(?:\s+browser)?|opera)"
    r"(?:\s.*)?$"
)


def is_browser(app: str | None) -> bool:
    """True when `app` (a reported or target app name) is a known web browser."""
    if not isinstance(app, str):
        return False
    name = re.sub(r"\.exe$", "", app.strip().lower()).strip()
    return name in _BROWSER_NAMES or bool(_BROWSER_FAMILY.match(name))


def _shortcut_keys(name: str, platform: str | None) -> tuple[str, ...]:
    mac = resolve_platform(platform) == "macos"
    if name == "back":
        return ("cmd", "[") if mac else ("alt", "left")
    if name == "forward":
        return ("cmd", "]") if mac else ("alt", "right")
    if name == "close_tab":
        return ("cmd", "w") if mac else ("control", "w")
    key = {"find": "f", "reload": "r", "new_tab": "t", "undo": "z", "copy": "c", "paste": "v"}[name]
    return ("cmd" if mac else "control", key)


_REPEAT = re.compile(
    r"^(?:(again|once\s+more|one\s+more\s+time|keep\s+going|keep\s+scrolling|scroll\s+more|more)"
    r"|((?:a\s+)?(?:little|tiny|bit|wee)(?:\s+bit)?\s+more))$",
    re.I,
)

# Korean phrases, by exact phrasing only, like the Spanish shortcuts: the
# whole request must be one phrase once spacing, final punctuation and the
# common polite endings (해줘, 주세요, ...) are normalized away. Unlike English
# there are no spaces between words to check a task word against, so every
# phrase is listed here and nothing is built from a stem at match time. Each
# maps to an intent that already exists; quoted text never matches.
_KO_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_KO_ENDS = " .!?。！？~…,，"
_KO_TAILS = sorted(
    {
        "해주시겠어요",
        "해주시겠습니까",
        "해주십시오",
        "해주세요",
        "해주실래요",
        "해줄래요",
        "주시겠어요",
        "주시겠습니까",
        "주십시오",
        "주세요",
        "주실래요",
        "해주실수있어요",
        "해주실수있어",
        "해줘요",
        "해줘",
        "해요",
        "하세요",
        "하십시오",
        "해라",
        "해",
        "줘요",
        "줘",
        "주라",
        "줄래요",
        "줄래",
        "세요",
        "으세요",
        "으십시오",
        "십시오",
        "부탁드립니다",
        "부탁드려요",
        "부탁드려",
        "부탁해요",
        "부탁해",
    },
    key=len,
    reverse=True,
)
_KO_TAIL = re.compile("(?:" + "|".join(map(re.escape, _KO_TAILS)) + ")$")
# The command's noun with its object particle (스크롤을 -> 스크롤).
_KO_PARTICLES = ("스크롤을", "페이지를", "탭을", "화면을", "창을")
_KO_COMMANDS: dict[str, tuple[str, ...]] = {
    "scroll_down": (
        "스크롤 아래",
        "스크롤 아래로",
        "스크롤 아래로 내려",
        "스크롤 아래로 내리",
        "스크롤 내려",
        "스크롤 내리",
        "스크롤 다운",
        "아래로 스크롤",
        "아래로 내려",
        "아래로 내리",
        "더 내려",
        "더 내리",
    ),
    "scroll_up": (
        "스크롤 위",
        "스크롤 위로",
        "스크롤 위로 올려",
        "스크롤 위로 올리",
        "스크롤 올려",
        "스크롤 올리",
        "스크롤 업",
        "위로 스크롤",
        "위로 올려",
        "위로 올리",
        "더 올려",
        "더 올리",
    ),
    "scroll_down_some": (
        "스크롤 조금 내려",
        "스크롤 조금만 내려",
        "스크롤 살짝 내려",
        "스크롤 살짝만 내려",
        "스크롤 아래로 조금 내려",
        "스크롤 아래로 조금만 내려",
        "스크롤 아래로 살짝 내려",
        "아래로 조금 내려",
        "아래로 조금만 내려",
        "아래로 살짝 내려",
        "조금 더 내려",
        "조금만 더 내려",
        "좀 더 내려",
        "좀만 더 내려",
        "살짝 더 내려",
    ),
    "scroll_up_some": (
        "스크롤 조금 올려",
        "스크롤 조금만 올려",
        "스크롤 살짝 올려",
        "스크롤 살짝만 올려",
        "스크롤 위로 조금 올려",
        "스크롤 위로 조금만 올려",
        "스크롤 위로 살짝 올려",
        "위로 조금 올려",
        "위로 조금만 올려",
        "위로 살짝 올려",
        "조금 더 올려",
        "조금만 더 올려",
        "좀 더 올려",
        "좀만 더 올려",
        "살짝 더 올려",
    ),
    "scroll_down_lot": (
        "스크롤 많이 내려",
        "스크롤 많이 아래로",
        "스크롤 아래로 많이 내려",
        "아래로 많이 내려",
        "많이 내려",
    ),
    "scroll_up_lot": (
        "스크롤 많이 올려",
        "스크롤 많이 위로",
        "스크롤 위로 많이 올려",
        "위로 많이 올려",
        "많이 올려",
    ),
    "scroll_top": (
        "맨 위로",
        "맨 위",
        "페이지 맨 위로",
        "페이지 맨 위",
        "스크롤 맨 위로",
        "스크롤 맨 위",
        "스크롤 맨 위로 올려",
        "스크롤 맨 위로 올리",
        "맨 위로 스크롤",
        "맨 위로 올려",
        "맨 위로 올리",
        "맨 위로 가",
        "제일 위로",
        "제일 위",
    ),
    "scroll_bottom": (
        "맨 아래로",
        "맨 아래",
        "페이지 맨 아래로",
        "페이지 맨 아래",
        "페이지 맨 아래로 내려",
        "스크롤 맨 아래로",
        "스크롤 맨 아래",
        "스크롤 맨 아래로 내려",
        "스크롤 맨 아래로 내리",
        "맨 아래로 스크롤",
        "맨 아래로 내려",
        "맨 아래로 내리",
        "맨 아래로 가",
        "제일 아래로",
        "제일 아래",
    ),
    "page_down": (
        "페이지 아래로",
        "페이지 아래",
        "페이지 아래로 내려",
        "페이지 내려",
        "페이지 내리",
        "페이지 다운",
        "한 페이지 아래로",
        "한 페이지 아래로 내려",
        "한 페이지 아래로 내리",
        "한 페이지 내려",
        "한 페이지 내리",
        "한 페이지 다운",
        "한 페이지 더 내려",
        "한 페이지 더 내리",
        "스크롤 한 페이지 내려",
        "스크롤 한 페이지 아래로",
        "스크롤 한 페이지 아래로 내려",
    ),
    "page_up": (
        "페이지 위로",
        "페이지 위",
        "페이지 위로 올려",
        "페이지 올려",
        "페이지 올리",
        "페이지 업",
        "한 페이지 위로",
        "한 페이지 위로 올려",
        "한 페이지 위로 올리",
        "한 페이지 올려",
        "한 페이지 올리",
        "한 페이지 업",
        "스크롤 한 페이지 올려",
        "스크롤 한 페이지 위로",
        "스크롤 한 페이지 위로 올려",
    ),
    "half_page_down": ("반 페이지 아래로", "반 페이지 내려", "반 페이지 내리", "반 페이지 다운"),
    "half_page_up": ("반 페이지 위로", "반 페이지 올려", "반 페이지 올리", "반 페이지 업"),
    "another_page": ("한 페이지 더", "한 화면 더"),
    "find": (
        "찾기",
        "페이지에서 찾기",
        "페이지 내 찾기",
        "페이지 안에서 찾기",
        "페이지에서 검색",
        "페이지 내 검색",
        "현재 페이지에서 찾기",
        "현재 페이지 찾기",
        "현재 페이지 검색",
        "이 페이지에서 찾기",
        "이 페이지 찾기",
        "화면에서 찾기",
        "찾기 열기",
        "찾기 창 열기",
        "페이지 찾기",
    ),
    "back": (
        "뒤로",
        "뒤로 가기",
        "뒤로 가",
        "뒤로 돌아가",
        "뒤로 돌아가기",
        "뒤로 이동",
        "이전 페이지",
        "이전 페이지로",
        "이전 페이지로 가",
        "이전 페이지로 이동",
        "이전 페이지로 돌아가",
        "이전 페이지로 돌아가기",
    ),
    "forward": ("앞으로", "앞으로 가기", "앞으로 가", "앞으로 이동"),
    "reload": (
        "새로고침",
        "새로고쳐",
        "새로고치",
        "리로드",
        "리프레시",
        "페이지 새로고침",
        "현재 페이지 새로고침",
        "이 페이지 새로고침",
        "페이지 리로드",
        "페이지 리프레시",
    ),
    "new_tab": (
        "새 탭",
        "새 탭 열기",
        "새 탭 열어",
        "새로운 탭",
        "새로운 탭 열기",
        "새로운 탭 열어",
    ),
    "close_tab": (
        "탭 닫기",
        "탭 닫아",
        "탭 닫",
        "현재 탭 닫기",
        "현재 탭 닫아",
        "이 탭 닫기",
        "이 탭 닫아",
        "활성 탭 닫기",
        "지금 탭 닫기",
    ),
    "undo": ("실행 취소", "실행취소", "되돌리기", "되돌려", "되돌리"),
    "copy": ("복사", "복사하기"),
    "paste": ("붙여넣기", "붙여넣어", "붙여넣"),
    "next_tab": ("다음 탭", "다음 탭으로", "다음 탭으로 가", "다음 탭으로 이동", "다음 탭 가", "다음 탭으로 가기"),
    "prev_tab": (
        "이전 탭",
        "이전 탭으로",
        "이전 탭으로 가",
        "이전 탭으로 이동",
        "이전 탭 가",
        "이전 탭으로 가기",
        "앞 탭",
        "앞 탭으로",
    ),
    "zoom_in": ("확대", "확대하기", "화면 확대", "페이지 확대", "줌 인", "크게 보기", "크기 확대"),
    "zoom_out": ("축소", "축소하기", "화면 축소", "페이지 축소", "줌 아웃", "작게 보기", "크기 축소"),
    "click": (
        "클릭",
        "클릭하기",
        "눌러",
        "여기 클릭",
        "여기를 클릭",
        "이거 클릭",
        "이것 클릭",
        "이걸 클릭",
        "저기 클릭",
        "그거 클릭",
        "그것 클릭",
        "여기 눌러",
        "이거 눌러",
    ),
    "double_click": ("더블클릭", "더블 클릭", "두 번 클릭", "두 번 눌러"),
    "right_click": (
        "우클릭",
        "우 클릭",
        "오른쪽 클릭",
        "오른쪽 버튼 클릭",
        "마우스 오른쪽 클릭",
        "우측 클릭",
    ),
    "repeat": (
        "다시",
        "다시 하기",
        "한 번 더",
        "다시 한 번",
        "계속",
        "계속 하기",
        "계속 스크롤",
        "이어서",
        "스크롤 더",
        "더 스크롤",
    ),
    "little_more": (
        "조금 더",
        "좀 더",
        "살짝 더",
        "약간 더",
        "조금만 더",
        "좀만 더",
        "살짝만 더",
        "스크롤 조금 더",
        "스크롤 좀 더",
    ),
}
_KO_PRESS = frozenset({"find", "back", "forward", "reload", "new_tab", "close_tab", "undo", "copy", "paste"})


def _ko_key(text: str) -> str:
    """Lookup key for a Korean phrase: no spacing, final punctuation or polite
    ending. Particles after the command's noun (스크롤을) and the softener 좀
    are dropped, but 좀 더 (a little more) keeps its 좀."""
    s = text.strip().rstrip(_KO_ENDS).strip()
    words = s.split()
    kept = []
    for i, word in enumerate(words):
        if word == "제발":
            continue
        if word == "좀" and not (i + 1 < len(words) and words[i + 1] == "더"):
            continue
        kept.append(word)
    key = "".join(kept)
    for particle in _KO_PARTICLES:
        key = key.replace(particle, particle[:-1])
    while (stripped := _KO_TAIL.sub("", key)) != key:
        key = stripped
    return key


_KO_LOOKUP = {_ko_key(phrase): tag for tag, phrases in _KO_COMMANDS.items() for phrase in phrases}


class InstantError(ValueError):
    """A matched command that cannot run here; the message is for the user."""


@dataclass(frozen=True)
class Intent:
    kind: str  # open | scroll | press | click | type | repeat
    text: str = ""  # open: the name; type: the text
    keys: tuple[str, ...] = ()
    dx: int = 0
    dy: int = 0
    button: str = "left"
    count: int = 1
    scale: float = 1.0  # repeat: 1 = again, 0.5 = a little more
    pages: float = 0.0  # scroll: signed pages (down > 0); plan() turns it into pixels of the frame


def _quoted(s: str) -> str | None:
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'“":
        return s[1:-1]
    if len(s) >= 2 and s[0] == "“" and s[-1] == "”":
        return s[1:-1]
    return None


def _match_korean(
    text: str,
    *,
    platform: str | None,
    app: str | None,
    last_scroll: tuple[float, int, int] | None,
    now: float | None,
) -> Intent | None:
    """The intent for a Korean phrase, or None (send it to the model)."""
    tag = _KO_LOOKUP.get(_ko_key(text))
    if tag is None:
        return None
    if tag in _KO_PRESS:
        if tag in BROWSER_ONLY and not is_browser(app):
            return None
        return Intent("press", keys=_shortcut_keys(tag, platform))
    if tag == "next_tab":
        return Intent("press", keys=("control", "tab"))
    if tag == "prev_tab":
        return Intent("press", keys=("control", "shift", "tab"))
    if tag in {"zoom_in", "zoom_out"}:
        shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"
        return Intent("press", keys=(shortcut, "=") if tag == "zoom_in" else (shortcut, "-"))
    if tag == "scroll_down":
        return Intent("scroll", dy=DEFAULT_NOTCHES * NOTCH_PX)
    if tag == "scroll_up":
        return Intent("scroll", dy=-DEFAULT_NOTCHES * NOTCH_PX)
    if tag == "scroll_down_some":
        return Intent("scroll", dy=NOTCH_PX)
    if tag == "scroll_up_some":
        return Intent("scroll", dy=-NOTCH_PX)
    if tag == "scroll_down_lot":
        return Intent("scroll", dy=8 * NOTCH_PX)
    if tag == "scroll_up_lot":
        return Intent("scroll", dy=-8 * NOTCH_PX)
    if tag in {"scroll_top", "scroll_bottom"}:
        # The largest page scroll the grammar allows (MAX_PAGES), top or bottom.
        return Intent("scroll", pages=-float(MAX_PAGES) if tag == "scroll_top" else float(MAX_PAGES))
    if tag == "page_down":
        return Intent("scroll", pages=1.0)
    if tag == "page_up":
        return Intent("scroll", pages=-1.0)
    if tag == "half_page_down":
        return Intent("scroll", pages=0.5)
    if tag == "half_page_up":
        return Intent("scroll", pages=-0.5)
    if tag == "another_page":
        if last_scroll is not None and now is not None:
            t, dx, dy = last_scroll
            if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
                return Intent("repeat", dx=dx, dy=dy)
        return Intent("scroll", pages=1.0)
    if tag in {"repeat", "little_more"}:
        if last_scroll is not None and now is not None:
            t, dx, dy = last_scroll
            if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
                return Intent("repeat", dx=dx, dy=dy, scale=0.5 if tag == "little_more" else 1.0)
        return None
    if tag == "click":
        return Intent("click")
    if tag == "double_click":
        return Intent("click", count=2)
    if tag == "right_click":
        return Intent("click", button="right")
    return None


def match(
    text: str,
    *,
    last_scroll: tuple[float, int, int] | None = None,
    now: float | None = None,
    platform: str | None = None,
    app: str | None = None,
) -> Intent | None:
    """The instant command `text` asks for, or None (send it to the model).

    `last_scroll` is (time, dx, dy) of the last scroll that ran in this
    session; "again" and "a little more" match only within 15 s of it.
    `platform` (session.create; None: the brain's own OS): zoom uses ctrl off macOS.
    `app` is the app input goes to (the target app, else the frontmost app
    the client reports; None: unknown). Find, back, forward, reload and new
    tab match only when it is a known browser (BROWSER_ONLY).
    """
    if not isinstance(text, str) or "\n" in text.strip() or len(text) > MAX_TYPE_CHARS + 16:
        return None
    # Do this before stripping sentence punctuation: a final dot or ! may
    # belong to the address. Keep multi-part requests on the planner path.
    request = _POLITE.sub("", text.strip())
    if please := _PLEASE_SUFFIX.search(request):
        request = request[: please.start()].rstrip().removesuffix(",")
    if match_open := re.fullmatch(r"open\s+(.+)", request, re.I):
        rest = match_open[1]
        quoted = _quoted(rest)
        if quoted is not None or not any(c.isspace() for c in rest):
            if link := instant_link(quoted or rest):
                return Intent("open", text=link)
    s = request.replace("’", "'").rstrip(" .!").strip()
    if not s:
        return None
    low = s.lower()
    # Split the verb on any whitespace run, not just a literal space: pasted
    # or dictated text may carry a tab or nonbreaking space after the verb
    # ("press\tcmd+t"), which must not send the command to the model (#422).
    verb_match = re.match(r"^(\S+)(?:\s+(.*))?$", s, re.S)
    if verb_match is None:
        return None
    verb = verb_match.group(1).lower()
    rest = (verb_match.group(2) or "").strip()

    # Quoted words are text to act on, never a shortcut ("search 'undo'").
    if not any(q in s for q in "\"'“”‘«»"):
        m = _SHORTCUT.match(low.lstrip("¡¿").strip())
        if m and m.lastgroup:
            if m.lastgroup in BROWSER_ONLY and not is_browser(app):
                # Not here, and not as anything else either: "open the find
                # bar" must not become `open "find bar"`.
                return None
            return Intent("press", keys=_shortcut_keys(m.lastgroup, platform))

    if verb == "type" and rest:
        q = _quoted(rest)
        if q is not None:
            body = q
        else:
            # Unquoted: literal text only when it does not read like a task
            # ("type a reply to Anna" goes to the model; quote it to type it).
            body = rest
            if _ARTICLE.match(body) or _TASKY.search(body):
                return None
        if not body or len(body) > MAX_TYPE_CHARS or "\n" in body or not body.isprintable():
            return None
        return Intent("type", text=body)

    if verb == "open" and rest:
        name = re.sub(r"^(the|my)\s+", "", rest, flags=re.I).strip()
        name = re.sub(r"\s(app|application)$", "", name, flags=re.I).strip()
        name = re.sub(r"\sfolder$", "", name, flags=re.I).strip()
        if (
            not name
            or len(name) > MAX_OPEN_CHARS
            or len(name.split()) > 4
            or not _OPEN_NAME.match(name)
            or _ARTICLE.match(name)
            or _TASKY.search(name)
            or name.lower() in {"tab", "window", "it", "this", "that", "up", "a new tab", "new tab"}
        ):
            return None
        return Intent("open", text=name)

    m = _SCROLL.match(low)
    if m:
        sign = 1 if m.group(1) == "down" else -1
        notches = DEFAULT_NOTCHES
        if m.group(2):
            notches = int(m.group(2))
            if not 1 <= notches <= MAX_NOTCHES:
                return None
        elif m.group(3):
            word = m.group(3)
            notches = 8 if "lot" in word else DEFAULT_NOTCHES if word == "more" else 1
        return Intent("scroll", dy=sign * notches * NOTCH_PX)

    m = _PAGE_SCROLL.match(low)
    if m:
        sign = 1 if m.group(1) == "down" else -1
        if m.group(2):
            return Intent("scroll", pages=sign * 0.5)
        n = _NUM.get(m.group(3)) or int(m.group(3))
        if not 1 <= n <= MAX_PAGES:
            return None
        return Intent("scroll", pages=float(sign * n))

    m = _PAGE_KEY.match(low)
    if m:
        return Intent("scroll", pages=1.0 if m.group(1) == "down" else -1.0)

    if _ANOTHER_PAGE.match(low):
        if last_scroll is not None and now is not None:
            t, dx, dy = last_scroll
            if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
                return Intent("repeat", dx=dx, dy=dy)
        if low.startswith("another") and "page" not in low and "screen" not in low:
            return None  # a bare "another" means nothing without a scroll just before
        return Intent("scroll", pages=1.0)

    m = _TAB.match(low)
    if m:
        keys = ("control", "tab") if m.group(1) == "next" else ("control", "shift", "tab")
        return Intent("press", keys=keys)

    m = _ZOOM.match(low)
    if m:
        shortcut = "cmd" if resolve_platform(platform) == "macos" else "control"  # ctrl on Windows and Linux
        return Intent("press", keys=(shortcut, "=") if m.group(1) == "in" else (shortcut, "-"))

    if verb == "press" and rest:
        chord = re.sub(r"^(the\s+)", "", rest, flags=re.I)
        chord = re.sub(r"\s(key|keys)$", "", chord, flags=re.I).strip()
        words = chord.replace("+", " ").split()
        if not words or len(words) > 5:
            return None
        keys = parse_combo("+".join(words))
        if keys is None:
            return None
        return Intent("press", keys=tuple(keys))

    # Korean phrases: exact match after spacing and polite endings are
    # normalized, with the same browser-only rule and the same quotes rule.
    if _KO_HANGUL.search(s) and not any(q in s for q in "\"'“”‘«»"):
        return _match_korean(s, platform=platform, app=app, last_scroll=last_scroll, now=now)

    m = _CLICK.match(low)
    if m:
        modifier = m.group(1)
        if modifier == "double":
            return Intent("click", count=2)
        if modifier == "right":
            return Intent("click", button="right")
        return Intent("click")

    m = _REPEAT.match(low)
    if m and last_scroll is not None and now is not None:
        t, dx, dy = last_scroll
        if 0 <= now - t <= REPEAT_WINDOW_S and (dx or dy):
            return Intent("repeat", dx=dx, dy=dy, scale=0.5 if m.group(2) else 1.0)
    return None


def _scaled(v: int, k: float) -> int:
    """`v` times `k`, at least one 40 px line, same direction."""
    if not v:
        return 0
    return int(math.copysign(max(40, round(abs(v) * k)), v))


def plan(intent: Intent, width: int, height: int, pointer: tuple[int, int] | None = None) -> list[str]:
    """Command lines for `intent` on a frame of `width` x `height` pixels.

    `pointer` is the user's pointer in that frame's pixels, or None when it
    is unknown or outside the frame. Scrolls land at the pointer when known
    (the pointer then does not jump), else at the frame centre. A click
    needs the pointer.
    """
    if width <= 0 or height <= 0:
        raise InstantError("no screen frame yet")
    if pointer is not None and not (0 <= pointer[0] < width and 0 <= pointer[1] < height):
        pointer = None
    x, y = pointer if pointer is not None else (width // 2, height // 2)
    k = intent.kind
    if k == "scroll":
        dy = intent.dy
        if intent.pages:
            dy = int(math.copysign(max(NOTCH_PX, round(abs(intent.pages) * height * PAGE_FRACTION)), intent.pages))
        return [f"scroll {x} {y} {intent.dx} {dy}"]
    if k == "repeat":
        return [f"scroll {x} {y} {_scaled(intent.dx, intent.scale)} {_scaled(intent.dy, intent.scale)}"]
    if k == "press":
        return ["press " + "+".join(intent.keys)]
    if k == "type":
        return ["type " + quote(intent.text)]
    if k == "open":
        if error := link_error(intent.text):
            raise InstantError(error)
        if len(intent.text) > MAX_LINK_CHARS:
            raise InstantError(f"open address exceeds {MAX_LINK_CHARS} characters")
        return ["open " + quote(intent.text)]
    if k == "click":
        if pointer is None:
            raise InstantError(
                "Point at what to click, then hold the talk keys and say “click”: "
                "the pointer is not over the screen Freefall sees."
            )
        if intent.count == 2:
            return [f"double {x} {y}"]
        return [f"click {x} {y}" + (" right" if intent.button == "right" else "")]
    raise InstantError(f"unknown instant command {k!r}")


def pointer_in_frame(gx: float, gy: float, frame, displays: dict) -> tuple[int, int] | None:
    """Global Quartz point -> pixels of `frame`, or None when outside it.

    A cropped frame (target-app capture) carries `region` [x, y, w, h] in
    global points; a whole-display frame maps through its display's origin
    and size from `session.create`.
    """
    if not (isinstance(gx, (int, float)) and isinstance(gy, (int, float)) and math.isfinite(gx) and math.isfinite(gy)):
        return None
    region = frame.meta.get("region")
    if isinstance(region, list) and len(region) == 4 and all(isinstance(v, (int, float)) for v in region):
        ox, oy, w_pt, h_pt = region
    else:
        d = displays.get(frame.meta.get("display"))
        if not d:
            return None
        try:
            ox, oy = float(d["origin"][0]), float(d["origin"][1])
            w_pt, h_pt = float(d["width_pt"]), float(d["height_pt"])
        except (KeyError, IndexError, TypeError, ValueError):
            return None
    if not (w_pt > 0 and h_pt > 0):
        return None
    lx, ly = gx - ox, gy - oy
    if not (0 <= lx < w_pt and 0 <= ly < h_pt):
        return None
    return int(lx * frame.width / w_pt), int(ly * frame.height / h_pt)
