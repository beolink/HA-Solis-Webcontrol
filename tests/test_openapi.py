"""The official API's signing and answers, without the network."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac

import pytest

from custom_components.solis_webcontrol import openapi


def test_signature_is_hmac_sha1_over_the_documented_lines() -> None:
    body = '{"inverterSn": "X", "cid": 636}'
    when = dt.datetime(2026, 12, 10, 9, 6, 23, tzinfo=dt.UTC)
    h = openapi.headers("1300386381676644416", "s3cret", "/v2/api/atRead", body, when)
    md5 = base64.b64encode(hashlib.md5(body.encode()).digest()).decode()
    assert h["Content-MD5"] == md5
    assert h["Date"] == "Thu, 10 Dec 2026 09:06:23 GMT"
    assert h["Content-Type"] == "application/json"
    message = f"POST\n{md5}\napplication/json\nThu, 10 Dec 2026 09:06:23 GMT\n/v2/api/atRead".encode()
    sig = base64.b64encode(hmac.new(b"s3cret", message, hashlib.sha1).digest()).decode()
    assert h["Authorization"] == f"API 1300386381676644416:{sig}"
    # A fixed value, so a change to the scheme shows.
    assert sig == openapi.sign("s3cret", md5, "Thu, 10 Dec 2026 09:06:23 GMT", "/v2/api/atRead")


def test_the_date_is_given_in_gmt_whatever_the_zone() -> None:
    cet = dt.timezone(dt.timedelta(hours=1))
    assert openapi.http_date(dt.datetime(2026, 12, 10, 10, 6, 23, tzinfo=cet)) == "Thu, 10 Dec 2026 09:06:23 GMT"


def test_batch_answer() -> None:
    data = [[{"cid": 636, "msg": "33"}, {"cid": "5921", "msg": "0"}], [{"cid": 56, "msg": "2026-12-10 10:06:23"}]]
    assert openapi.batch_values(data) == {636: "33", 5921: "0", 56: "2026-12-10 10:06:23"}
    with pytest.raises(openapi.OpenApiError):
        openapi.batch_values({"msg": "x"})


def test_error_codes() -> None:
    assert isinstance(openapi.error_for("B0072", "offline"), openapi.InverterOffline)
    assert isinstance(openapi.error_for("B0610", "no"), openapi.NoPermission)
    err = openapi.error_for("B0001", "other")
    assert type(err) is openapi.OpenApiError and err.code == "B0001"


class _Resp:
    def __init__(self, status: int, text: str) -> None:
        self.status, self._text = status, text

    async def text(self) -> str:
        return self._text

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc) -> None:
        return None


class _Session:
    def __init__(self, answers: list[tuple[int, str]]) -> None:
        self.answers = answers
        self.posts: list[tuple[str, bytes, dict]] = []

    def post(self, url, data=None, headers=None):
        self.posts.append((url, data, headers))
        return _Resp(*self.answers.pop(0))


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(openapi, "SPACING_S", 0)
    monkeypatch.setattr(openapi, "RETRY_WAIT_S", 0)


async def test_read_control_and_the_secret_never_sent() -> None:
    session = _Session([(200, '{"code":"0","data":{"msg":"43605"}}'),
                        (200, '{"code":"0","data":[{"code":"0","msg":"ok"}]}')])
    api = openapi.SolisOpenApi(session, "KEY", "SECRET", "SN1")
    assert await api.read(6798) == "43605"
    await api.control(5921, "1", "0")
    url, body, headers = session.posts[1]
    assert url.endswith("/v2/api/control")
    assert b'"yuanzhi": "0"' in body and b'"value": "1"' in body
    for _, body, headers in session.posts:
        assert b"SECRET" not in body and all("SECRET" not in v for v in headers.values())


async def test_offline_is_not_retried_and_busy_is() -> None:
    session = _Session([(200, '{"code":"B0072","msg":"offline"}')])
    with pytest.raises(openapi.InverterOffline):
        await openapi.SolisOpenApi(session, "K", "S", "SN").read(636)
    assert len(session.posts) == 1
    session = _Session([(200, '{"code":"B0119","msg":"busy"}'), (200, '{"code":"0","data":{"msg":"1"}}')])
    assert await openapi.SolisOpenApi(session, "K", "S", "SN").read(636) == "1"
    assert len(session.posts) == 2


async def test_a_refused_control_inside_the_data() -> None:
    session = _Session([(200, '{"code":"0","data":[{"code":"B0610","msg":"no permission"}]}')])
    with pytest.raises(openapi.NoPermission):
        await openapi.SolisOpenApi(session, "K", "S", "SN").control(184, "100")
