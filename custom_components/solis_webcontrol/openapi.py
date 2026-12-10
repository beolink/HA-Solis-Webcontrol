"""The official SolisCloud API (port 13333): the inverter's own settings,
read and written as Modbus through the data logger.

Used for battery control through the inverter's time slots (slots.py) when
the owner has entered an API key id and secret (Configure). The key is the
owner's, from SolisCloud's API management; the secret signs every request
and is never logged.

Signing: HMAC-SHA1 over ``POST\\n<Content-MD5>\\napplication/json\\n<Date>\\n<path>``
with the secret, sent as ``Authorization: API <key id>:<signature>``.

* ``/v2/api/atRead``: one cid, answer ``data.msg``.
* ``/v2/api/atReadBatch``: several cids, answer a list of lists of
  ``{cid, msg}``.
* ``/v2/api/control``: one cid and its new value; ``yuanzhi`` carries the old
  value where the register is a bit mask (the slot switches).

SolisCloud allows two calls a second; calls here are spaced and run one at a
time.
"""

from __future__ import annotations

import asyncio
import base64
import datetime as dt
import hashlib
import hmac
import json
import logging
import time
from typing import Any

import aiohttp

from .client import PortalError

_LOGGER = logging.getLogger(__name__)

OPENAPI_BASE = "https://www.soliscloud.com:13333"
READ = "/v2/api/atRead"
READ_BATCH = "/v2/api/atReadBatch"
CONTROL = "/v2/api/control"

OFFLINE_CODES = frozenset({"B0072"})                  # the inverter is offline
NO_PERMISSION_CODES = frozenset({"B0610"})
#: Worth one more try after a pause (the same list as solis_cloud_control's).
TRANSIENT_CODES = frozenset({"S9999", "B0119", "B0173", "B0250", "B0115", "B0180"})
TIMEOUT_S = 30
SPACING_S = 0.6           # two calls a second at most
RETRIES = 2
RETRY_WAIT_S = 2.0


class OpenApiError(PortalError):
    """The official API refused or did not answer."""


class InverterOffline(OpenApiError):
    """B0072: SolisCloud has no link to the inverter now."""


class NoPermission(OpenApiError):
    """B0610: the key may not read or write this cid."""


def content_md5(body: str) -> str:
    return base64.b64encode(hashlib.md5(body.encode()).digest()).decode()


def http_date(now: dt.datetime) -> str:
    return now.astimezone(dt.UTC).strftime("%a, %d %b %Y %H:%M:%S GMT")


def sign(secret: str, md5: str, date: str, path: str) -> str:
    message = "\n".join(["POST", md5, "application/json", date, path])
    return base64.b64encode(hmac.new(secret.encode(), message.encode(), hashlib.sha1).digest()).decode()


def headers(key_id: str, secret: str, path: str, body: str, now: dt.datetime) -> dict[str, str]:
    md5 = content_md5(body)
    date = http_date(now)
    return {
        "Content-MD5": md5,
        "Content-Type": "application/json",
        "Date": date,
        "Authorization": f"API {key_id}:{sign(secret, md5, date, path)}",
    }


def error_for(code: str, message: str) -> OpenApiError:
    if code in OFFLINE_CODES:
        return InverterOffline(message, code)
    if code in NO_PERMISSION_CODES:
        return NoPermission(message, code)
    return OpenApiError(message, code)


def batch_values(data: Any) -> dict[int, str]:
    """``atReadBatch``'s answer as cid to value."""
    out: dict[int, str] = {}
    if not isinstance(data, list):
        raise OpenApiError("atReadBatch answered no list")
    for group in data:
        for item in group if isinstance(group, list) else [group]:
            if isinstance(item, dict) and "cid" in item and "msg" in item:
                out[int(item["cid"])] = str(item["msg"])
    return out


class SolisOpenApi:
    """One inverter through the official API."""

    def __init__(self, session: aiohttp.ClientSession, key_id: str, secret: str, inverter_sn: str,
                 *, base: str = OPENAPI_BASE) -> None:
        self._session = session
        self._key_id = key_id
        self._secret = secret
        self.inverter_sn = inverter_sn
        self._base = base
        self._lock = asyncio.Lock()
        self._last_call = 0.0

    async def _post(self, path: str, payload: dict[str, Any]) -> Any:
        body = json.dumps(payload)
        for attempt in range(RETRIES + 1):
            try:
                return await self._once(path, body)
            except InverterOffline:
                raise
            except OpenApiError as err:
                if attempt == RETRIES or not (err.code in TRANSIENT_CODES or str(err.code or "").startswith("5")):
                    raise
                _LOGGER.debug("%s: %s, trying again", path, err)
                await asyncio.sleep(RETRY_WAIT_S * (attempt + 1))
        raise AssertionError("unreachable")

    async def _once(self, path: str, body: str) -> Any:
        async with self._lock:
            wait = self._last_call + SPACING_S - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_call = time.monotonic()
            try:
                async with asyncio.timeout(TIMEOUT_S):
                    async with self._session.post(
                            self._base + path, data=body.encode(),
                            headers=headers(self._key_id, self._secret, path, body, dt.datetime.now(dt.UTC))) as resp:
                        text = await resp.text()
                        if resp.status != 200:
                            raise OpenApiError(f"HTTP {resp.status} on {path}: {text[:200]}", str(resp.status))
            except (aiohttp.ClientError, TimeoutError) as err:
                raise OpenApiError(f"{path}: {err!r}", "S9999") from err
        try:
            answer = json.loads(text)
        except ValueError as err:
            raise OpenApiError(f"{path}: the answer is not JSON") from err
        code = str(answer.get("code", ""))
        if code != "0":
            raise error_for(code, f"{path}: {answer.get('msg') or 'code ' + code} ({code})")
        return answer.get("data")

    async def read(self, cid: int) -> str:
        data = await self._post(READ, {"inverterSn": self.inverter_sn, "cid": cid})
        if not isinstance(data, dict) or "msg" not in data:
            raise OpenApiError(f"atRead of {cid} answered no value")
        return str(data["msg"])

    async def read_batch(self, cids: list[int]) -> dict[int, str]:
        data = await self._post(READ_BATCH, {"inverterSn": self.inverter_sn, "cids": ",".join(map(str, cids))})
        return batch_values(data)

    async def control(self, cid: int, value: str, old: str | None = None) -> None:
        payload: dict[str, Any] = {"inverterSn": self.inverter_sn, "cid": cid, "value": value}
        if old is not None:
            payload["yuanzhi"] = old
        _LOGGER.debug("control %s = %s", cid, value)
        data = await self._post(CONTROL, payload)
        for item in data if isinstance(data, list) else []:
            code = str(item.get("code", "0")) if isinstance(item, dict) else "0"
            if code != "0":
                raise error_for(code, f"control {cid}: {item.get('msg') or code} ({code})")
