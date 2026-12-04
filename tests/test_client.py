"""The portal transport: signing, bodies, answers, and logging in again."""

from __future__ import annotations

import json

import pytest

from custom_components.solis_webcontrol import client as c


def test_signature_vector() -> None:
    # The scheme the live portal accepted on 2026-12-04: the same request with
    # one character more in the key was refused with "wrong sign".
    raw = b'{"id":"1","localTime":1796400000000,"localTimeZone":1,"language":"2"}'
    md5 = c.content_md5(raw)
    assert md5 == "AevrvQ0UVIzMu02bqUeFAw=="
    assert c.signature(c.web_key(), "/inverter/detail", md5, "Fri, 04 Dec 2026 17:20:00 GMT") == \
        "CvkJC9RFZefJKxJtfbLQgGsBl2g="


def test_headers_carry_the_signature_and_the_token_only_when_there_is_one() -> None:
    raw = b"{}"
    h = c.signed_headers("/station/list", raw, date="D", device_id="x" * 64, token=None)
    assert h["Authorization"].startswith("WEB 2424:")
    assert h["Content-MD5"] == c.content_md5(raw)
    assert h["X-Cloud-Platform"] == "GLY" and h["platform"] == "Web"
    assert "token" not in h
    assert c.signed_headers("/x", raw, date="D", device_id="x", token="t")["token"] == "t"


def test_body_is_trimmed_and_stamped_like_the_page() -> None:
    body = c.prepare_body({"a": " x ", "b": "", "c": None, "d": 0, "e": []}, now_ms=5, utc_offset_h=1.0)
    assert body == {"a": "x", "d": 0, "e": [], "localTime": 5, "localTimeZone": 1, "language": "2"}
    assert c.prepare_body({}, now_ms=1, utc_offset_h=5.5)["localTimeZone"] == 5.5
    assert c.body_bytes({"a": "å"}) == '{"a":"å"}'.encode()


def test_password_is_md5_hex_of_the_trimmed_password() -> None:
    assert c.password_hash(" secret ") == "5ebe2294ecd0e0f08eab7690d2a6ee69"


def test_unwrap() -> None:
    assert c.unwrap({"code": "0", "data": {"x": 1}}) == {"x": 1}
    with pytest.raises(c.PortalError) as err:
        c.unwrap({"code": "B0001", "msg": "nope"})
    assert err.value.code == "B0001" and str(err.value) == "nope"
    with pytest.raises(c.PortalError):
        c.unwrap("<html>")


def test_records_and_cid_values() -> None:
    assert c._records({"page": {"records": [{"id": 1}, None]}}) == [{"id": 1}]
    assert c._records([{"id": 2}]) == [{"id": 2}]
    assert c._cid_values([{"cid": 5946, "msg": "10:00-10:10"}, [{"cid": "5948", "msg": 3}], {"x": 1}]) == \
        {5946: "10:00-10:10", 5948: "3"}


class FakeResponse:
    def __init__(self, status: int, payload) -> None:
        self.status = status
        self._text = payload if isinstance(payload, str) else json.dumps(payload)

    async def text(self) -> str:
        return self._text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> None:
        return None


class FakeSession:
    """Answers by path, in order, and records what was sent."""

    def __init__(self, answers: dict[str, list]) -> None:
        self.answers = {k: list(v) for k, v in answers.items()}
        self.sent: list[tuple[str, dict, dict]] = []

    def post(self, url, data=None, headers=None, timeout=None):
        path = url.split("/api", 1)[1]
        self.sent.append((path, json.loads(data), headers))
        return FakeResponse(200, self.answers[path].pop(0))


async def test_login_then_call_and_token_header() -> None:
    session = FakeSession({
        "/user/login2": [{"code": "0", "data": {"token": "tok", "userName": "x"}}],
        "/inverter/detail": [{"code": "0", "data": {"pac": 1}}],
    })
    client = c.SolisWebClient(session, "owner", "pw", utc_offset_h=1)
    assert await client.inverter_detail("42") == {"pac": 1}
    login_path, login_body, _ = session.sent[0]
    assert login_path == "/user/login2"
    assert login_body["userInfo"] == "owner" and login_body["passWord"] == c.password_hash("pw")
    assert login_body["yingZhenType"] == 1
    _path, body, headers = session.sent[1]
    assert body["id"] == "42" and headers["token"] == "tok"


async def test_a_lost_session_logs_in_again_once() -> None:
    session = FakeSession({
        "/user/login2": [{"code": "0", "data": {}}, {"code": "0", "data": {}}],
        "/station/detailMix": [{"code": "Z0001", "msg": "gone"}, {"code": "0", "data": {"power": 1}}],
    })
    client = c.SolisWebClient(session, "owner", "pw")
    assert await client.station_detail("7") == {"power": 1}
    assert [p for p, _b, _h in session.sent] == ["/user/login2", "/station/detailMix", "/user/login2",
                                                 "/station/detailMix"]


async def test_refused_login_is_an_auth_error_and_verification_is_told_apart() -> None:
    client = c.SolisWebClient(FakeSession({"/user/login2": [{"code": "B0002", "msg": "wrong"}]}), "o", "p")
    with pytest.raises(c.AuthError) as err:
        await client.login()
    assert err.value.code == "B0002"
    client = c.SolisWebClient(FakeSession({"/user/login2": [{"code": "4", "msg": "sms"}]}), "o", "p")
    with pytest.raises(c.AuthError) as err:
        await client.login()
    assert err.value.code in c.VERIFICATION_CODES


async def test_write_cid_reads_the_per_command_verdict() -> None:
    session = FakeSession({
        "/user/login2": [{"code": "0", "data": {}}],
        "/device/atCommand": [{"code": "0", "data": [{"code": "0", "msg": "ok"}]},
                              {"code": "0", "data": [{"code": "1", "msg": "inverter refused"}]}],
    })
    client = c.SolisWebClient(session, "o", "p")
    await client.write_cid("9", 5948, "10", old="0")
    _p, body, _h = session.sent[1]
    assert body["cid"] == 5948 and body["value"] == "10" and body["yuanzhi"] == "0"
    assert body["deviceId"] == "9" and body["deviceType"] == "inverter"
    with pytest.raises(c.PortalError, match="inverter refused"):
        await client.write_cid("9", 5948, "11")


_DARK_REFUSAL = {"code": "1", "msg": "You have saved settings in the dark theme. Please switch dark theme \n"
                                     "to configure(App: Me->Theme->Dark. Web:Top Nav Bar->Dark) "}


def test_theme_refusals_are_told_apart() -> None:
    assert c.theme_asked_for(_DARK_REFUSAL) == "dark"
    assert c.theme_asked_for({"code": "1", "msg": "saved in the light theme"}) == "light"
    assert c.theme_asked_for({"code": "0", "msg": "dark theme"}) is None
    assert c.theme_asked_for({"code": "1", "msg": "other"}) is None


async def test_the_strategy_switch_goes_in_the_dark_theme() -> None:
    session = FakeSession({
        "/user/login2": [{"code": "0", "data": {"token": "t"}}],
        "/seng/stationStrategy/runtime/switch": [{"code": "0", "data": None}],
    })
    client = c.SolisWebClient(session, "owner", "pw")
    await client.set_strategy_running("7", False)
    path, body, headers = session.sent[1]
    assert path == "/seng/stationStrategy/runtime/switch"
    assert body["stationId"] == "7" and body["targetStatus"] == 0 and headers["X-Theme"] == "dark"


async def test_a_refusal_naming_the_other_theme_is_sent_again_in_it() -> None:
    session = FakeSession({
        "/user/login2": [{"code": "0", "data": {}}],
        "/seng/stationStrategy/runtime/switch": [{"code": "1", "msg": "You have saved settings in the light theme."},
                                                 {"code": "0", "data": None}],
    })
    client = c.SolisWebClient(session, "owner", "pw")
    await client.set_strategy_running("7", True)
    themes = [h["X-Theme"] for p, _b, h in session.sent if p.startswith("/seng")]
    assert themes == ["dark", "light"]
    # the same refusal twice is not sent a third time
    session.answers["/seng/stationStrategy/runtime/switch"] = [
        {"code": "1", "msg": "saved in the dark theme"}, {"code": "1", "msg": "saved in the light theme"}]
    try:
        await client.set_strategy_running("7", True)
    except c.PortalError as err:
        assert "light theme" in str(err)
    else:
        raise AssertionError("expected a refusal")
