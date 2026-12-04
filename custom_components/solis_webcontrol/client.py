"""The transport: SolisCloud's web portal, spoken the way its own page speaks it.

Everything that knows about the portal lives here, behind ``SolisTransport``.
When Solis grants access to the official SolisCloud API (KeyId/KeySecret on
https://www.soliscloud.com:13333), a client for it implements the same
protocol and the rest of the integration does not change.

The portal (PROTOCOL.md):

* every request is a JSON POST to ``https://www.soliscloud.com/api<path>``,
  signed like the official API: ``Content-MD5`` is base64(MD5(body)), and
  ``Authorization`` is ``WEB 2424:`` + base64(HMAC-SHA1(key, "POST\\n" + md5 +
  "\\napplication/json\\n" + date + "\\n" + path)). The key is the one the
  portal's JavaScript gives every browser; it identifies the web client, not
  the user;
* the page adds ``localTime`` (ms), ``localTimeZone`` (hours) and ``language``
  to every body;
* ``/user/login2`` takes the user name and the MD5 of the password, and the
  session is a cookie (and a token header where the answer carries one);
* an answer is ``{"success", "code", "msg", "data"}``; ``code`` "0" is good and
  "Z0001" means the session is gone.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from email.utils import formatdate
from typing import Any, Protocol

import aiohttp

from .const import PORTAL_BASE, PORTAL_KEY_ID, PORTAL_LANGUAGE, PORTAL_VERSION

_LOGGER = logging.getLogger(__name__)

# The portal page's own key, split and base64-encoded in its JavaScript the
# same way (Aee in the page bundle). Public: every visitor's browser has it.
_WEB_KEY_PARTS = ("NTcwNDM4MzUzNjYwNGE4Yg==", "Yjk0YzgzZWJjMDU5YWE4Yw==")

SESSION_GONE = "Z0001"
#: The portal's page sends the theme it shows (light or dark) with every
#: request, and SolisCloud refuses a settings change made in the other theme
#: than the one the settings were saved in ("You have saved settings in the
#: dark theme. Please switch dark theme to configure"). Dark is what the
#: plant this was built for answers to; a refusal naming the other theme
#: switches the client over and the request is sent once more.
DEFAULT_THEME = "dark"
_THEME_REFUSAL = re.compile(r"\b(dark|light) theme\b", re.IGNORECASE)
# Login answers that are not a wrong password: the account must confirm a
# code by e-mail or SMS, or activate its e-mail, before the portal lets it in.
VERIFICATION_CODES = {"3", "4", "5"}
TIMEOUT = aiohttp.ClientTimeout(total=30)


class PortalError(Exception):
    """The portal could not be reached or refused a request."""

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


class AuthError(PortalError):
    """The login was refused: a wrong user name or password, or an account
    the portal wants verified first. Retrying with the same password does
    not help, and repeated failures make the portal ask for a captcha."""


class SolisTransport(Protocol):
    """What the integration needs from SolisCloud, whichever API serves it."""

    async def login(self) -> None: ...
    async def stations(self) -> list[dict[str, Any]]: ...
    async def inverters(self, station_id: str) -> list[dict[str, Any]]: ...
    async def station_detail(self, station_id: str) -> dict[str, Any]: ...
    async def inverter_detail(self, inverter_id: str) -> dict[str, Any]: ...
    async def read_cids(self, inverter_id: str, cids: list[int]) -> dict[int, str]: ...
    async def write_cid(self, inverter_id: str, cid: int, value: str, old: str | None = None) -> None: ...
    async def strategy_check(self, station_id: str) -> dict[str, Any]: ...
    async def set_strategy_running(self, station_id: str, running: bool) -> None: ...
    async def strategies(self, station_id: str, touscd_version: Any = "") -> list[dict[str, Any]]: ...
    async def strategy_rule(self, station_id: str, strategy_code: str, touscd_version: Any = "") -> dict[str, Any]: ...


def web_key() -> str:
    return "".join(base64.b64decode(p).decode() for p in _WEB_KEY_PARTS)


def body_bytes(body: dict[str, Any]) -> bytes:
    """The body as the page's JSON.stringify writes it: compact, UTF-8."""
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()


def content_md5(raw: bytes) -> str:
    return base64.b64encode(hashlib.md5(raw).digest()).decode()  # noqa: S324 - the portal's scheme


def signature(key: str, path: str, md5: str, date: str) -> str:
    to_sign = f"POST\n{md5}\napplication/json\n{date}\n{path}"
    digest = hmac.new(key.encode(), to_sign.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def password_hash(password: str) -> str:
    """The login form sends the MD5 of the trimmed password, in hex."""
    return hashlib.md5(password.strip().encode()).hexdigest()  # noqa: S324 - the portal's scheme


def prepare_body(body: dict[str, Any], *, now_ms: int, utc_offset_h: float) -> dict[str, Any]:
    """What the page does to a body before it signs it: trim strings, drop
    empty and null values, and add the local time, offset and language."""
    out: dict[str, Any] = {}
    for key, value in body.items():
        if isinstance(value, str):
            value = value.strip()
        if value is None or value == "":
            continue
        out[key] = value
    out["localTime"] = now_ms
    out["localTimeZone"] = int(utc_offset_h) if float(utc_offset_h).is_integer() else utc_offset_h
    out["language"] = PORTAL_LANGUAGE
    return out


def theme_asked_for(answer: Any) -> str | None:
    """The theme a refusal asks for, or None when it is no theme refusal."""
    if not isinstance(answer, dict) or str(answer.get("code")) == "0":
        return None
    found = _THEME_REFUSAL.search(str(answer.get("msg") or ""))
    return found.group(1).lower() if found else None


def signed_headers(path: str, raw: bytes, *, date: str, device_id: str, token: str | None,
                   theme: str = DEFAULT_THEME) -> dict[str, str]:
    md5 = content_md5(raw)
    headers = {
        "Content-MD5": md5,
        "Authorization": f"WEB {PORTAL_KEY_ID}:{signature(web_key(), path, md5, date)}",
        "Time": date,
        "Content-Type": "application/json;charset=UTF-8",
        "language": PORTAL_LANGUAGE,
        "Device-Id": device_id,
        "Version": PORTAL_VERSION,
        "platform": "Web",
        "X-Cloud-Platform": "GLY",
        "X-Theme": theme,
    }
    if token:
        headers["token"] = token
    return headers


def unwrap(answer: Any) -> Any:
    """The data of a good answer; PortalError for anything else."""
    if not isinstance(answer, dict):
        raise PortalError("the portal answered something that is not JSON")
    code = str(answer.get("code"))
    if code == "0":
        return answer.get("data")
    raise PortalError(str(answer.get("msg") or f"the portal answered code {code}"), code)


def _records(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        page = data.get("page") if isinstance(data.get("page"), dict) else data
        records = page.get("records")
        return [r for r in records or [] if isinstance(r, dict)]
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    return []


def _cid_values(data: Any) -> dict[int, str]:
    """atReadBatch answers a list of {cid, msg} (sometimes a list of lists)."""
    out: dict[int, str] = {}
    items: list[Any] = data if isinstance(data, list) else []
    flat: list[Any] = []
    for item in items:
        flat.extend(item if isinstance(item, list) else [item])
    for item in flat:
        if not isinstance(item, dict) or item.get("cid") is None:
            continue
        try:
            out[int(item["cid"])] = "" if item.get("msg") is None else str(item["msg"])
        except (TypeError, ValueError):
            continue
    return out


class SolisWebClient:
    """SolisTransport over the web portal. One request at a time; a lost
    session logs in again once, transparently."""

    def __init__(self, session: aiohttp.ClientSession, username: str, password: str,
                 *, utc_offset_h: float = 0.0) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._utc_offset_h = utc_offset_h
        self._token: str | None = None
        self._logged_in = False
        self._device_id = secrets.token_hex(32)
        self._lock = asyncio.Lock()
        self._theme = DEFAULT_THEME

    @property
    def logged_in(self) -> bool:
        return self._logged_in

    async def _post(self, path: str, body: dict[str, Any]) -> Any:
        prepared = prepare_body(body, now_ms=int(time.time() * 1000), utc_offset_h=self._utc_offset_h)
        raw = body_bytes(prepared)
        headers = signed_headers(path, raw, date=formatdate(usegmt=True), device_id=self._device_id,
                                 token=self._token, theme=self._theme)
        try:
            async with self._session.post(f"{PORTAL_BASE}{path}", data=raw, headers=headers,
                                          timeout=TIMEOUT) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise PortalError(f"HTTP {resp.status} on {path}: {text[:200]}", str(resp.status))
        except (aiohttp.ClientError, asyncio.TimeoutError) as err:
            raise PortalError(f"{path}: {err!r}") from err
        try:
            return json.loads(text)
        except ValueError as err:
            raise PortalError(f"{path}: the answer is not JSON") from err

    async def login(self) -> None:
        async with self._lock:
            await self._login()

    async def _login(self) -> None:
        self._token = None
        self._logged_in = False
        answer = await self._post("/user/login2", {
            "userInfo": self._username,
            "passWord": password_hash(self._password),
            "yingZhenType": 1,
        })
        code = str(answer.get("code")) if isinstance(answer, dict) else None
        if code != "0":
            msg = str(answer.get("msg") or "") if isinstance(answer, dict) else ""
            if code in VERIFICATION_CODES:
                raise AuthError(f"the portal wants the account verified first ({msg or code})", code)
            raise AuthError(msg or f"login refused (code {code})", code)
        data = answer.get("data") if isinstance(answer.get("data"), dict) else {}
        token = data.get("token") or answer.get("token")
        self._token = str(token) if token else None
        self._logged_in = True
        _LOGGER.debug("Logged in to the SolisCloud portal (token header: %s)", "yes" if self._token else "no")

    async def call(self, path: str, body: dict[str, Any]) -> Any:
        """A request in a session, logging in first or again when needed."""
        async with self._lock:
            if not self._logged_in:
                await self._login()
            answer = await self._post(path, body)
            if isinstance(answer, dict) and str(answer.get("code")) == SESSION_GONE:
                _LOGGER.debug("Portal session gone on %s; logging in again", path)
                await self._login()
                answer = await self._post(path, body)
            theme = theme_asked_for(answer)
            if theme is not None and theme != self._theme:
                _LOGGER.debug("Portal wants the %s theme on %s; sending it again so", theme, path)
                self._theme = theme
                answer = await self._post(path, body)
            return unwrap(answer)

    async def stations(self) -> list[dict[str, Any]]:
        data = await self.call("/station/list", {
            "pageNo": 1, "pageSize": 50, "states": "0", "stationType": "1",
            "selectAreaValue": [], "dataNumber": 0,
        })
        return _records(data)

    async def inverters(self, station_id: str) -> list[dict[str, Any]]:
        data = await self.call("/inverter/listV2", {
            "stationType": 0, "currentPage": 1, "pageSize": 50, "pageNo": 1, "stationId": str(station_id),
        })
        return _records(data)

    async def station_detail(self, station_id: str) -> dict[str, Any]:
        data = await self.call("/station/detailMix", {
            "id": str(station_id), "sence": "v2", "needCheckSingleInverter": False,
        })
        return data if isinstance(data, dict) else {}

    async def inverter_detail(self, inverter_id: str) -> dict[str, Any]:
        data = await self.call("/inverter/detail", {"id": str(inverter_id)})
        return data if isinstance(data, dict) else {}

    async def read_cids(self, inverter_id: str, cids: list[int]) -> dict[int, str]:
        data = await self.call("/device/atReadBatch", {
            "cids": ",".join(str(c) for c in cids), "deviceId": str(inverter_id), "deviceType": "inverter",
        })
        return _cid_values(data)

    async def write_cid(self, inverter_id: str, cid: int, value: str, old: str | None = None) -> None:
        body: dict[str, Any] = {"cid": cid, "value": str(value), "deviceId": str(inverter_id),
                                "deviceType": "inverter"}
        if old is not None:
            body["yuanzhi"] = str(old)
        data = await self.call("/device/atCommand", body)
        first = data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else {}
        if isinstance(data, list) and str(first.get("code", "0")) != "0":
            raise PortalError(str(first.get("msg") or f"the inverter refused cid {cid}"), str(first.get("code")))

    async def strategy_check(self, station_id: str) -> dict[str, Any]:
        """Whether Solis's smart control may be started on this plant, as the
        portal asks before its own switch turns it on: ``status`` 0 means
        yes, ``popAgreement`` that the owner must first accept an agreement
        in the portal (PROTOCOL.md)."""
        data = await self.call("/seng/stationStrategies", {"stationId": str(station_id)})
        return data if isinstance(data, dict) else {}

    async def set_strategy_running(self, station_id: str, running: bool) -> None:
        """Start or stop Solis's smart control (Solis AI), the portal's
        "EMS management mode" switch. Stopped, Solis no longer writes
        charge and discharge schedules to the inverter."""
        await self.call("/seng/stationStrategy/runtime/switch",
                        {"stationId": str(station_id), "targetStatus": 1 if running else 0})

    async def strategies(self, station_id: str, touscd_version: Any = "") -> list[dict[str, Any]]:
        """The strategies the portal's EMS window offers this plant (Solis AI,
        Peak-Valley Arbitrage, scheduled plans, real-time control ...), each
        with its ``strategyCode`` and ``strategyTemplateCode``. Read only."""
        data = await self.call("/seng/stationStrategies", {
            "stationId": str(station_id), "touscdVersion": touscd_version, "scene": "v2"})
        return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []

    async def strategy_rule(self, station_id: str, strategy_code: str, touscd_version: Any = "") -> dict[str, Any]:
        """A strategy's saved rule as the EMS window loads it before showing
        its form: for real-time control the actions it offers
        (``deviceActionVos``) and the battery's limits. Read only."""
        data = await self.call("/seng/stationStrategy/rule", {
            "stationId": str(station_id), "strategyCode": str(strategy_code), "touscdVersion": touscd_version})
        return data if isinstance(data, dict) else {}
