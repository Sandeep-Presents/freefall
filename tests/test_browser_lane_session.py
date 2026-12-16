"""Browser lane through a real session (#135 slice 2): the planner sees page
rows merged after AX rows; a gated page press acts via DevTools (fake), a
risky page button asks first, Dry-run only plans. No real browser/network."""

import asyncio
from contextlib import asynccontextmanager


from freefall.act.browser import DevToolsClient
from freefall.config import Config
from freefall.decide.fake import FakeDecider
from freefall.providers.fake import FakeProvider
from freefall.server.session import HEADER, Session
from test_browser_lane import PAGE, FakeWS, TARGETS
from test_protocol_spec import errors, jpeg
from test_routine_steps import BUTTON, FIELD, SEND, table


class BrowserApp:
    """test_routines.App shape + a fake DevTools browser."""

    def __init__(self, tmp_path, *, mode="background", approve=True):
        self.events = []
        self.sent = []
        self.commands = []
        self.approve = approve
        self.reply = {"ok": True}
        self.after = None
        self.ws = FakeWS(PAGE)
        self.browser = DevToolsClient(
            "127.0.0.1",
            9222,
            http_get=lambda url: _targets(url),
            ws_connect=lambda url, **kw: self.ws,
        )
        self.browser.viewport = "0,0,1280,800"
        self.session = Session(
            Config(provider="fake", decider="fake", data_dir=str(tmp_path), app_response_timeout_s=0.1),
            self,
        )
        self.session.browser_client = self.browser

    async def receive(self, kind, **data):
        from test_protocol_spec import client_says

        await client_says(self.session, kind, self.sent, **data)

    async def send(self, message):
        import json

        event = json.loads(message)
        self.events.append(event)
        data = event["data"]
        if event["type"] == "computer.commands":
            cmd = data["cmds"][0]
            self.commands.append(cmd)
            if self.after:
                self.after(self)
            await self.receive("computer.command.results", results=[dict(cmd_id=cmd["cmd_id"], at=0.5, ok=True)])
        elif event["type"] == "confirm.request":
            if self.approve is None:
                return
            await self.receive("confirm.reply", confirm_id=data["confirm_id"], approved=self.approve)

    def frame(self, *elements):
        seq = self.session.ring.seq + 1
        self.session.clock.t0_mono -= 0.05
        self.session.media(HEADER.pack(1, 0.1, seq) + jpeg())
        self.session.elements.put(table(*elements, seq=seq))

    def data(self, kind):
        return [e["data"] for e in self.events if e["type"] == kind]

    @property
    def lines(self):
        return [c["line"] for c in self.commands]


async def _targets(url):
    assert url.endswith("/json/list")
    return TARGETS


@asynccontextmanager
async def browser_app(tmp_path, monkeypatch, *, mode="background", approve=True):
    monkeypatch.setattr("freefall.server.session.get_decider", lambda *_: FakeDecider({"step_done": 1.0}))
    client = BrowserApp(tmp_path, mode=mode, approve=approve)
    try:
        await client.session.create(
            dict(mode=mode, modes=[mode, "dry-run"], target_app="FixtureApp", capabilities=["routines"])
        )
        client.frame(FIELD, BUTTON, SEND)
        client.after = lambda c: c.frame(FIELD, BUTTON, SEND)
        yield client
        for event in client.events:
            assert not errors(event), errors(event)
    finally:
        await client.session.close()


def test_planner_sees_page_rows_and_press_acts_via_devtools(tmp_path, monkeypatch):
    async def run():
        async with browser_app(tmp_path, monkeypatch) as client:
            # AX rows are #1..#3 (FIELD, BUTTON, SEND); page rows follow.
            planner = FakeProvider(script=['press #4\ndone "added"\n'])
            monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)
            await client.receive("input.text.append", text="add it to the cart")
            await asyncio.wait_for(client.session.job, timeout=6)
            prompt = planner.calls[0]["messages"][1].content
            assert "Add to cart" in prompt  # page row reached the planner
            mouse = client.ws.calls("Input.dispatchMouseEvent")
            assert [m["params"]["type"] for m in mouse] == ["mouseMoved", "mousePressed", "mouseReleased"]
            assert client.lines == ['done "added"']  # only the done line went to the OS client

    asyncio.run(run())


def test_risky_page_button_asks_before_devtools_input(tmp_path, monkeypatch):
    async def run():
        page = dict(PAGE)
        page = {
            **PAGE,
            "elements": [
                {
                    "role": "button",
                    "name": "Send message",
                    "value": "",
                    "disabled": False,
                    "x": 10,
                    "y": 20,
                    "w": 120,
                    "h": 32,
                }
            ],
        }
        async with browser_app(tmp_path, monkeypatch, approve=False) as client:
            client.ws.payload = page
            planner = FakeProvider(script=['press #4\ndone "sent"\n'])
            monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)
            await client.receive("input.text.append", text="send it")
            await asyncio.wait_for(client.session.job, timeout=6)
            assert client.data("confirm.request"), "gate must ask for a Send button"
            assert not client.ws.calls("Input.dispatchMouseEvent")  # declined: no CDP input

    asyncio.run(run())


def test_dry_run_page_press_only_plans(tmp_path, monkeypatch):
    async def run():
        async with browser_app(tmp_path, monkeypatch, mode="dry-run") as client:
            planner = FakeProvider(script=['press #4\ndone "added"\n'])
            monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)
            await client.receive("input.text.append", text="add it to the cart")
            await asyncio.wait_for(client.session.job, timeout=6)
            assert not client.ws.calls("Input.dispatchMouseEvent")

    asyncio.run(run())
