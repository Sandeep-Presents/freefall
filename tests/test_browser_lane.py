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
    def __init__(self, payload):
        self.payload = payload
        self.sent = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def send(self, message):
        self.sent.append(message)

    async def recv(self):
        return json.dumps(self.payload)


def fake_client(targets, page=PAGE):
    async def http_get(url):
        assert url == "http://127.0.0.1:9222/json/list"
        return targets

    ws = FakeWS({"id": 1, "result": {"result": {"value": page}}})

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
        ws.payload = {"id": 1, "result": {"result": {}}}
        with pytest.raises(BrowserLaneError, match="unreadable"):
            await client.page_elements()

    asyncio.run(run())
