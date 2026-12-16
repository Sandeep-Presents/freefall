"""Browser lane slice 1 (#135): loopback-only DevTools listing, offline.

Fake HTTP + fake WebSocket transports stand in for the browser; no real
browser, port or network is involved. Password inputs must never appear.
"""

import asyncio
import json

import pytest

from freefall.act.browser import (
    BrowserLaneError,
    DevToolsClient,
    _PAGE_SCRIPT,
    get_client,
    lane_host_port,
)
from freefall.config import Config

PAGE = {
    "url": "https://shop.example/cart",
    "title": "Cart",
    "elements": [
        {"role": "button", "name": "Add to cart", "value": "", "disabled": False, "x": 10, "y": 20, "w": 120, "h": 32},
        {"role": "textbox", "name": "Email", "value": "a@b.c", "disabled": False, "x": 10, "y": 60, "w": 200, "h": 28},
        {"role": "link", "name": "Checkout", "value": "", "disabled": True, "x": 10, "y": 100, "w": 90, "h": 24},
        {"role": "weird", "name": "", "value": "", "disabled": False, "x": 0, "y": 0, "w": 0, "h": 0},
        "not-a-dict",
    ],
}


class FakeWS:
    """Answers each CDP request by id, like a real browser: Runtime.evaluate
    gets `value`, everything else gets an empty result."""

    def __init__(self, payload=None, *, settle=None):
        self.payload = payload
        self.settle = settle if settle is not None else {"ready": "complete", "pending": 0}
        self.sent = []
        self._pending_id = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, message):
        self.sent.append(message)
        self._pending_id = json.loads(message).get("id")

    async def recv(self):
        request = json.loads(self.sent[-1]) if self.sent else {}
        if request.get("method") == "Runtime.evaluate":
            expression = request.get("params", {}).get("expression", "")
            if self.payload is not None and "elements" in expression:
                return json.dumps({"id": self._pending_id, "result": {"result": {"value": self.payload}}})
            if "pending" in expression:  # the settle probe
                return json.dumps({"id": self._pending_id, "result": {"result": {"value": self.settle}}})
            return json.dumps({"id": self._pending_id, "result": {"result": {"value": None}}})
        return json.dumps({"id": self._pending_id, "result": {}})

    def methods(self):
        return [json.loads(m).get("method") for m in self.sent]

    def calls(self, method):
        return [json.loads(m) for m in self.sent if json.loads(m).get("method") == method]


def fake_client(targets, page=PAGE):
    async def http_get(url):
        assert url == "http://127.0.0.1:9222/json/list"
        return targets

    ws = FakeWS(page)

    def ws_connect(url, **kwargs):
        assert url == "ws://127.0.0.1:9222/devtools/page/ABC"
        return ws

    return DevToolsClient("127.0.0.1", 9222, http_get=http_get, ws_connect=ws_connect), ws


def test_lane_off_by_default_connects_nowhere():
    assert get_client("") is None
    assert get_client("off") is None
    assert Config().browser_lane == ""


@pytest.mark.parametrize(
    "spec,host,port",
    [
        ("127.0.0.1:9222", "127.0.0.1", 9222),
        ("localhost:9223", "localhost", 9223),
        ("[::1]:9222", "::1", 9222),
        ("9224", "127.0.0.1", 9224),
    ],
)
def test_loopback_specs(spec, host, port):
    assert lane_host_port(spec) == (host, port)


@pytest.mark.parametrize(
    "spec",
    [
        "192.168.1.10:9222",  # LAN: refused
        "example.com:9222",  # a name may resolve off this Mac: refused
        "ws://127.0.0.1:9222/x",  # a URL is not a lane spec
        "127.0.0.1:0",
        "127.0.0.1:99999",
        "127.0.0.1:abc",
        ":9222",
        "",
        "off",
    ],
)
def test_non_loopback_specs_are_refused(spec):
    with pytest.raises(BrowserLaneError):
        lane_host_port(spec)


def test_page_script_never_reads_passwords():
    # The exclusion happens in the page, before any value is read.
    assert "password" in _PAGE_SCRIPT
    assert "continue" in _PAGE_SCRIPT


def test_lists_active_tab_elements_as_a_page_table():
    async def run():
        targets = [
            {"type": "browser", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/browser/X"},
            {"type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/ABC"},
        ]
        client, ws = fake_client(targets)
        page = await client.page_elements()
        assert page.url == "https://shop.example/cart" and page.title == "Cart"
        assert [r["name"] for r in page.rows] == ["Add to cart", "Email", "Checkout"]
        sent = json.loads(ws.sent[0])
        assert sent["method"] == "Runtime.evaluate" and "password" in sent["params"]["expression"]
        table = page.table("page1", frame_seq=7, width=1280, height=800)
        assert table.frame_seq == 7 and len(table) == 3
        first = table.get(1)
        assert first["role"] == "AXButton" and first["source"] == "page" and first["title"] == "Add to cart"
        assert table.get(2)["role"] == "AXTextField" and table.get(2)["value"] == "a@b.c"
        assert table.get(3)["enabled"] is False  # the disabled link

    asyncio.run(run())


def test_no_page_tab_is_an_error_not_a_crash():
    async def run():
        client, _ws = fake_client([{"type": "browser"}])
        with pytest.raises(BrowserLaneError, match="no page tab"):
            await client.page_elements()

    asyncio.run(run())


def test_non_loopback_browser_url_is_refused():
    async def run():
        targets = [{"type": "page", "webSocketDebuggerUrl": "ws://192.168.1.10:9222/devtools/page/A"}]
        client, _ws = fake_client(targets)
        with pytest.raises(BrowserLaneError, match="non-loopback"):
            await client.page_elements()

    asyncio.run(run())


def test_unreadable_browser_reply_is_an_error():
    async def run():
        client, ws = fake_client([{"type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/ABC"}])
        ws.payload = {"unexpected": True}
        with pytest.raises(BrowserLaneError, match="unreadable"):
            await client.page_elements()

    asyncio.run(run())


TARGETS = [{"type": "page", "webSocketDebuggerUrl": "ws://127.0.0.1:9222/devtools/page/ABC"}]
BUTTON_ROW = {
    "role": "button",
    "name": "Add to cart",
    "value": "",
    "disabled": False,
    "x": 10,
    "y": 20,
    "w": 120,
    "h": 32,
}
TEXT_ROW = {"role": "textbox", "name": "Email", "value": "", "disabled": False, "x": 10, "y": 60, "w": 200, "h": 28}


def test_press_clicks_the_row_centre_then_settles():
    async def run():
        client, ws = fake_client(TARGETS)
        out = await client.act("press", BUTTON_ROW)
        assert out == {"settled": True}
        mouse = [c["params"] for c in ws.calls("Input.dispatchMouseEvent")]
        assert [m["type"] for m in mouse] == ["mouseMoved", "mousePressed", "mouseReleased"]
        assert all((m["x"], m["y"]) == (70, 36) for m in mouse)  # centre of the box
        assert ws.methods()[0] == "Runtime.enable"

    asyncio.run(run())


def test_type_focuses_then_inserts_text():
    async def run():
        client, ws = fake_client(TARGETS)
        out = await client.act("type", TEXT_ROW, text="hello@example.com")
        assert out["settled"] is True
        inserted = ws.calls("Input.insertText")
        assert len(inserted) == 1 and inserted[0]["params"]["text"] == "hello@example.com"
        mouse = [c["params"]["type"] for c in ws.calls("Input.dispatchMouseEvent")]
        assert mouse == ["mouseMoved", "mousePressed", "mouseReleased"]

    asyncio.run(run())


def test_focus_only_clicks_without_typing():
    async def run():
        client, ws = fake_client(TARGETS)
        await client.act("focus", TEXT_ROW)
        assert not ws.calls("Input.insertText")

    asyncio.run(run())


def test_disabled_press_is_refused_before_connecting():
    async def run():
        client, ws = fake_client(TARGETS)
        with pytest.raises(BrowserLaneError, match="disabled"):
            await client.act("press", dict(BUTTON_ROW, disabled=True))
        assert ws.sent == []

    asyncio.run(run())


def test_stop_between_events_sends_nothing_further():
    async def run():
        client, ws = fake_client(TARGETS)
        with pytest.raises(BrowserLaneError, match="stopped"):
            await client.act("press", BUTTON_ROW, should_stop=lambda: True)
        mouse = [c["params"]["type"] for c in ws.calls("Input.dispatchMouseEvent")]
        assert mouse == ["mouseMoved"]  # moved, then stopped before pressing

    asyncio.run(run())


def test_unsettled_page_times_out_instead_of_hanging():
    async def run():
        client, ws = fake_client(TARGETS)
        ws.settle = {"ready": "loading", "pending": 3}
        out = await client.act("press", BUTTON_ROW)
        assert out == {"settled": False}

    asyncio.run(run())


def test_map_page_rows_needs_a_verified_viewport():
    from freefall.elements import map_page_rows

    rows = [{"x": 10, "y": 20, "w": 120, "h": 32, "css_w": 1280, "css_h": 800}]
    assert map_page_rows(rows, "", 1280, 800) == []  # no box: guess nothing
    assert map_page_rows(rows, "garbage", 1280, 800) == []
    mapped = map_page_rows(rows, "100,50,1380,850", 1280, 800)
    assert mapped[0]["x"] == 110 and mapped[0]["y"] == 70


def test_merge_keeps_ax_numbers_and_appends_page_rows():
    from freefall.elements import ElementTable, merge_page_table

    base = ElementTable("ax1", 3, 1280, 800, {1: {"role": "AXButton", "x": 0, "y": 0, "w": 10, "h": 10, "title": "AX"}})
    page = ElementTable(
        "page",
        3,
        1280,
        800,
        {1: {"role": "AXButton", "x": 5, "y": 5, "w": 10, "h": 10, "source": "page", "title": "Page"}},
    )
    merged = merge_page_table(base, page)
    assert merged.table == "ax1"
    assert merged.get(1)["title"] == "AX" and merged.get(2)["source"] == "page"
    assert merge_page_table(None, page) is page


def test_doctor_browser_check():
    from freefall.cli import browser_check
    from freefall.config import Config

    line, fix = browser_check(Config())
    assert line.startswith("off") and fix is None
    line, fix = browser_check(Config(browser_lane="192.168.1.10:9222"))
    assert line.startswith("MISCONFIGURED") and "loopback" in line and fix

    async def up(_client):
        return "tab open: Example"

    line, fix = browser_check(Config(browser_lane="127.0.0.1:9222", browser_viewport="0,0,1280,800"), probe=up)
    assert "ok, tab open: Example" in line and fix is None

    async def down(_client):
        raise RuntimeError("connection refused")

    line, fix = browser_check(Config(browser_lane="127.0.0.1:9222"), probe=down)
    assert line.startswith("NOT REACHABLE") and "never launches a browser" in fix
