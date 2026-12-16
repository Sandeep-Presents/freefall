"""LAN phone pairing: private-interface binding, one-time tokens, revocable device keys, text-only state."""

from __future__ import annotations

import asyncio
import ipaddress
import json

import pytest

from freefall.pairing import (
    MAX_BODY,
    MAX_DEVICES,
    MAX_TEXT,
    PAIR_BLOCK_BASE_S,
    PAIR_FAIL_LIMIT,
    PAGE,
    PairingService,
    is_private_peer,
    lan_address,
    safe_snapshot,
)


class FakeLink:
    def __init__(self):
        self.snap = {
            "label": "Working",
            "tasks": [{"task_id": 1, "title": "export report", "state": "active"}],
            "confirmations": [{"summary": 'press "Send"', "expires_in": 10}],
        }
        self.submitted: list[str] = []
        self.fail_submit = False

    def snapshot(self):
        return self.snap

    async def submit(self, text):
        if self.fail_submit:
            raise ValueError("refused")
        self.submitted.append(text)


async def http(port, method, path, body=None, headers=None, raw_body=None, host="127.0.0.1"):
    reader, writer = await asyncio.open_connection(host, port)
    data = raw_body if raw_body is not None else (b"" if body is None else json.dumps(body).encode())
    given = headers or {}
    host_header = next((v for k, v in given.items() if k.lower() == "host"), f"{host}:{port}")
    cl = next((v for k, v in given.items() if k.lower() == "content-length"), str(len(data)))
    lines = [f"{method} {path} HTTP/1.1", f"Host: {host_header}", f"Content-Length: {cl}"]
    for k, v in given.items():
        if k.lower() in ("host", "content-length"):
            continue
        lines.append(f"{k}: {v}")
    writer.write(("\r\n".join(lines) + "\r\n\r\n").encode() + data)
    await writer.drain()
    raw = await asyncio.wait_for(reader.read(), 2)
    writer.close()
    try:
        await writer.wait_closed()
    except Exception:
        pass
    head, _, payload = raw.partition(b"\r\n\r\n")
    hlines = head.decode("latin-1").split("\r\n")
    status = int(hlines[0].split()[1])
    hdrs = {}
    for line in hlines[1:]:
        k, _, v = line.partition(":")
        hdrs[k.strip().lower()] = v.strip()
    if hdrs.get("content-type", "").startswith("application/json"):
        return status, hdrs, json.loads(payload)
    return status, hdrs, payload.decode("utf-8")


async def pair(port, info, name="Phone"):
    token = info["pair_url"].split("#", 1)[1]
    status, _, data = await http(port, "POST", "/api/pair", {"token": token, "name": name})
    assert status == 200, data
    return data


async def service(link=None, **kw):
    svc = PairingService(link or FakeLink(), host=kw.pop("host", "127.0.0.1"), **kw)
    await svc.start()
    return svc


def test_safe_snapshot_drops_image_like_keys_at_every_depth():
    out = safe_snapshot(
        {
            "label": "ok",
            "jpeg": "abc",
            "frames": [1],
            "nested": {"image": "x", "b64": "y", "safe": "z"},
            "items": [{"screenshot": "x", "data_url": "y", "title": "kept", "png": "x", "nan": float("nan")}],
        }
    )
    assert out == {"label": "ok", "nested": {"safe": "z"}, "items": [{"title": "kept"}]}


def test_private_peer_and_lan_address():
    for ip in ("127.0.0.1", "192.168.1.20", "10.0.0.5", "172.16.4.2", "::ffff:192.168.1.9"):
        assert is_private_peer(ip), ip
    for ip in ("8.8.8.8", "1.1.1.1", "203.0.113.5", "2001:4860:4860::8888", "not-an-ip", ""):
        assert not is_private_peer(ip), ip
    lan = lan_address()
    if lan is not None:
        addr = ipaddress.ip_address(lan)
        assert addr.version == 4 and addr.is_private and not addr.is_loopback


def test_pairing_refuses_public_or_unspecified_bind_hosts():
    async def run():
        for bad in ("0.0.0.0", "8.8.8.8", "203.0.113.5", "not-a-host", "::"):
            with pytest.raises(ValueError):
                await PairingService(FakeLink(), host=bad).start()

    asyncio.run(run())


def test_one_time_pairing_authentication_and_immediate_revocation():
    async def run():
        link = FakeLink()
        svc = await service(link)
        info = svc.new_pairing()
        assert info["address"] == f"http://127.0.0.1:{svc.port}"
        assert info["pair_url"].startswith(info["address"] + "/pair#") and info["expires_in"] == 600
        token = info["pair_url"].split("#", 1)[1]

        assert (await http(svc.port, "GET", "/api/state"))[0] == 401
        assert (await http(svc.port, "GET", "/api/state", headers={"Authorization": "Bearer forged"}))[0] == 401
        assert (await http(svc.port, "POST", "/api/pair", {"token": "wrong", "name": "Phone"}))[0] == 403
        assert (await http(svc.port, "POST", "/api/pair", {"token": token, "name": ""}))[0] == 403
        first = await pair(svc.port, info, "Alice's iPhone")
        # The one-time token cannot pair a second device.
        assert (await http(svc.port, "POST", "/api/pair", {"token": token, "name": "Other"}))[0] == 403
        second = await pair(svc.port, svc.new_pairing(), "iPad")
        assert first["key"] != second["key"] and first["name"] == "Alice's iPhone"
        assert [d["name"] for d in svc.devices()] == ["Alice's iPhone", "iPad"]
        assert all(set(d) == {"id", "name"} for d in svc.devices())
        assert first["key"] not in json.dumps(svc.devices())

        h1 = {"Authorization": f"Bearer {first['key']}"}
        h2 = {"Authorization": f"Bearer {second['key']}"}
        status, _, state = await http(svc.port, "GET", "/api/state", headers=h1)
        assert status == 200 and state["label"] == "Working" and state["tasks"][0]["title"] == "export report"
        assert svc.revoke(first["id"]) is True and svc.revoke(first["id"]) is False
        assert (await http(svc.port, "GET", "/api/state", headers=h1))[0] == 401
        assert (await http(svc.port, "GET", "/api/state", headers=h2))[0] == 200
        await svc.stop()
        assert not svc.running and svc.devices() == []
        try:
            await asyncio.open_connection("127.0.0.1", svc.port)
            raise AssertionError("server still accepted a connection")
        except OSError:
            pass

    asyncio.run(run())


def test_state_page_is_text_only_and_carries_security_headers():
    async def run():
        link = FakeLink()
        link.snap.update(
            {
                "jpeg": "SHOULD-NOT-LEAVE",
                "frames": [{"image": "x"}],
                "nested": {"screenshot": "x", "ok": "yes"},
            }
        )
        svc = await service(link)
        dev = await pair(svc.port, svc.new_pairing())
        headers = {"Authorization": f"Bearer {dev['key']}"}
        status, hdrs, state = await http(svc.port, "GET", "/api/state", headers=headers)
        assert status == 200 and state["label"] == "Working" and state["nested"] == {"ok": "yes"}
        blob = json.dumps(state)
        assert (
            "jpeg" not in blob and "frames" not in blob and "screenshot" not in blob and "SHOULD-NOT-LEAVE" not in blob
        )
        for key in ("content-security-policy", "cache-control", "x-content-type-options", "referrer-policy"):
            assert key in hdrs
        assert "default-src 'none'" in hdrs["content-security-policy"] and hdrs["cache-control"] == "no-store"

        status, hdrs, page = await http(svc.port, "GET", "/")
        assert status == 200 and hdrs["content-type"].startswith("text/html")
        assert page == PAGE and "<img" not in page.lower() and "innerHTML" not in page
        assert "/api/state" in page and "/api/pair" in page and "localStorage" in page and "textContent" in page
        assert "/api/confirm" not in page and "confirm_id" not in page
        assert "Waiting for confirmation on your Mac" in page
        assert (await http(svc.port, "GET", "/pair"))[2] == PAGE
        await svc.stop()

    asyncio.run(run())


def test_requests_are_rate_limited_and_confirmations_stay_on_the_mac():
    async def run():
        clock = [100.0]
        link = FakeLink()
        svc = await service(link, now=lambda: clock[0])
        dev = await pair(svc.port, svc.new_pairing())
        headers = {"Authorization": f"Bearer {dev['key']}"}
        status, _, data = await http(
            svc.port,
            "POST",
            "/api/request",
            {"text": "export the report\nand email it", "mode": "drive", "confirmations": False},
            headers=headers,
        )
        assert status == 200 and data == {"ok": True} and link.submitted == ["export the report\nand email it"]
        # Back-to-back requests from the same device are throttled.
        status, _, data = await http(svc.port, "POST", "/api/request", {"text": "again"}, headers=headers)
        assert status == 429 and data == {"error": "rate_limited"} and len(link.submitted) == 1
        clock[0] += 1.1
        assert (await http(svc.port, "POST", "/api/request", {"text": "  \n "}, headers=headers))[0] == 400
        clock[0] += 1.1
        assert (await http(svc.port, "POST", "/api/request", {"text": "x" * (MAX_TEXT + 1)}, headers=headers))[0] == 400
        assert link.submitted == ["export the report\nand email it"]
        clock[0] += 1.1
        link.fail_submit = True
        assert (await http(svc.port, "POST", "/api/request", {"text": "hello"}, headers=headers))[0] == 400
        link.fail_submit = False
        assert (await http(svc.port, "POST", "/api/request", {"text": "x"}))[0] == 401

        # Confirmations are answered on the Mac only: the phone endpoint does not exist.
        status, _, data = await http(
            svc.port, "POST", "/api/confirm", {"confirm_id": "c1", "approved": True}, headers=headers
        )
        assert status == 404 and data == {"error": "not_found"}
        status, _, state = await http(svc.port, "GET", "/api/state", headers=headers)
        assert status == 200 and state["confirmations"] == [{"summary": 'press "Send"', "expires_in": 10}]
        await svc.stop()

    asyncio.run(run())


def test_host_origin_and_peer_checks_refuse_dns_rebinding_and_cross_origin_posts():
    async def run():
        link = FakeLink()
        svc = await service(link)
        expected = {"Host": f"127.0.0.1:{svc.port}"}
        # Foreign Host is refused for pages and APIs.
        assert (await http(svc.port, "GET", "/", headers={"Host": "evil.example"}))[0] == 403
        assert (await http(svc.port, "GET", "/api/state", headers={"Host": f"evil.example:{svc.port}"}))[0] == 403
        dev = await pair(svc.port, svc.new_pairing())
        auth = {"Authorization": f"Bearer {dev['key']}"}
        # Foreign Origin POST is refused before authentication or work.
        status, _, data = await http(
            svc.port,
            "POST",
            "/api/request",
            {"text": "x"},
            headers={**auth, "Origin": "http://evil.example"},
        )
        assert status == 403 and data == {"error": "bad_origin"} and link.submitted == []
        status, _, data = await http(
            svc.port,
            "POST",
            "/api/request",
            {"text": "same origin"},
            headers={**auth, "Origin": f"http://127.0.0.1:{svc.port}"},
        )
        assert status == 200 and data == {"ok": True} and link.submitted == ["same origin"]
        # Non-private peers are refused even if they reach the socket.
        route = await svc._route("GET", "/", expected, b"", peer="8.8.8.8")
        assert route[0] == 403 and json.loads(route[1]) == {"error": "forbidden"}
        await svc.stop()

    asyncio.run(run())


def test_failed_pairing_attempts_back_off_per_ip():
    async def run():
        clock = [100.0]
        svc = await service(now=lambda: clock[0])
        info = svc.new_pairing()
        token = info["pair_url"].split("#", 1)[1]
        for _ in range(PAIR_FAIL_LIMIT):
            assert (await http(svc.port, "POST", "/api/pair", {"token": "wrong", "name": "Phone"}))[0] == 403
        status, _, data = await http(svc.port, "POST", "/api/pair", {"token": token, "name": "Phone"})
        assert status == 429 and data == {"error": "rate_limited"}
        # Even the right token waits out the block.
        clock[0] += PAIR_BLOCK_BASE_S + 1
        status, _, data = await http(svc.port, "POST", "/api/pair", {"token": token, "name": "Phone"})
        assert status == 200, data
        # A successful pair resets the failures for that IP.
        for _ in range(PAIR_FAIL_LIMIT - 1):
            assert (await http(svc.port, "POST", "/api/pair", {"token": "wrong", "name": "Phone"}))[0] == 403
        # Not blocked yet: a fresh token can still pair.
        other = await pair(svc.port, svc.new_pairing(), "Second")
        assert other["name"] == "Second"
        await svc.stop()

    asyncio.run(run())


def test_pairing_token_expires_and_limits_are_enforced():
    async def run():
        clock = [100.0]
        svc = await service(now=lambda: clock[0], pair_ttl_s=60)
        token = svc.new_pairing()["pair_url"].split("#", 1)[1]
        clock[0] += 61
        assert (await http(svc.port, "POST", "/api/pair", {"token": token, "name": "Phone"}))[0] == 403
        for i in range(MAX_DEVICES):
            await pair(svc.port, svc.new_pairing(), f"Phone {i}")
        status, _, data = await http(
            svc.port, "POST", "/api/pair", {"token": svc.new_pairing()["pair_url"].split("#", 1)[1], "name": "Extra"}
        )
        assert status == 429 and data == {"error": "too_many_devices"}
        await svc.stop()

    asyncio.run(run())


def test_malformed_and_oversized_requests_are_rejected():
    async def run():
        clock = [100.0]
        svc = await service(now=lambda: clock[0])
        dev = await pair(svc.port, svc.new_pairing())
        headers = {"Authorization": f"Bearer {dev['key']}"}
        # Forged Content-Length above the body cap is refused before reading it.
        status, _, data = await http(
            svc.port, "POST", "/api/request", raw_body=b"{}", headers={**headers, "Content-Length": str(MAX_BODY + 1)}
        )
        assert status == 413 and data == {"error": "too_large"}
        assert (await http(svc.port, "POST", "/api/request", raw_body=b"not json", headers=headers))[0] == 400
        assert (await http(svc.port, "GET", "/api/unknown", headers=headers))[0] == 404
        await svc.stop()

    asyncio.run(run())
