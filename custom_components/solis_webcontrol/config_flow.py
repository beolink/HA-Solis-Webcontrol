"""Config, re-authentication and options flow for Solis Webcontrol.

The user name and password are the plant owner's SolisCloud login. The
portal hands out no refresh token, so the password is kept in the config
entry (Home Assistant's .storage, in plain text) to log in again when the
session ends. README: risks.

The options take an optional key for the official SolisCloud API (key id and
secret from SolisCloud's API management), typed by the owner, for battery
control through the inverter's time slots (slots.py). The key is checked by
reading the inverter's slot mode before it is kept, in the entry's options
like the password. Where the Solis Cloud Control integration already has a
key for the same inverter, a box copies it once into these options; nothing
is shared afterwards.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession, async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import parse, utc_offset_h
from .client import AuthError, PortalError, SolisWebClient
from .const import (
    CLOUD_CONTROL_DOMAIN,
    CONF_API_KEY_ID,
    CONF_API_SECRET,
    CONF_CONTROL_METHOD,
    CONF_COPY_CLOUD_CONTROL_KEY,
    CONF_DASHBOARD,
    CONF_INVERTER_ID,
    CONF_INVERTER_SN,
    CONF_PASSWORD,
    CONF_PREFIX,
    CONF_SCAN_INTERVAL,
    CONF_SEND_STATISTICS,
    CONF_STATION_ID,
    CONF_USERNAME,
    DEFAULT_PREFIX,
    DEFAULT_SCAN_INTERVAL_S,
    DOMAIN,
    METHOD_REALTIME,
    METHOD_SLOTS,
    MIN_SCAN_INTERVAL_S,
)

_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

# Addresses go in as placeholders: hassfest wants none in the strings.
STATS_PLACEHOLDERS = {
    "endpoint": "stats.rnet.se",
    "privacy_url": "https://stats.rnet.se/integritet",
}


def _auth_error(err: AuthError) -> str:
    from .client import VERIFICATION_CODES

    return "account_verification" if err.code in VERIFICATION_CODES else "invalid_auth"


class SolisWebcontrolConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._username = ""
        self._password = ""
        self._prefix = DEFAULT_PREFIX
        self._client: SolisWebClient | None = None
        self._stations: list[dict[str, Any]] = []
        self._station: dict[str, Any] | None = None
        self._inverters: list[dict[str, Any]] = []
        self._portal_message: str = ""
        self._title = ""
        self._data: dict[str, Any] = {}

    def _new_client(self, username: str, password: str) -> SolisWebClient:
        return SolisWebClient(async_create_clientsession(self.hass), username, password,
                              utc_offset_h=utc_offset_h())

    async def _login(self, username: str, password: str) -> dict[str, str]:
        client = self._new_client(username, password)
        try:
            await client.login()
        except AuthError as err:
            self._portal_message = str(err)
            return {"base": _auth_error(err)}
        except PortalError as err:
            self._portal_message = str(err)
            return {"base": "cannot_connect"}
        self._client, self._username, self._password = client, username, password
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._prefix = user_input[CONF_PREFIX].strip() or DEFAULT_PREFIX
            errors = await self._login(user_input[CONF_USERNAME].strip(), user_input[CONF_PASSWORD])
            if not errors:
                try:
                    self._stations = await self._client.stations()
                except PortalError as err:
                    self._portal_message = str(err)
                    errors = {"base": "cannot_connect"}
                else:
                    if not self._stations:
                        errors = {"base": "no_stations"}
                    elif len(self._stations) == 1:
                        return await self._pick_station(self._stations[0])
                    else:
                        return await self.async_step_station()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_USERNAME, default=self._username): str,
                vol.Required(CONF_PASSWORD): _PASSWORD,
                vol.Required(CONF_PREFIX, default=self._prefix): str,
            }),
            errors=errors,
            description_placeholders={"portal_message": self._portal_message},
        )

    async def async_step_station(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            chosen = next(s for s in self._stations if str(s.get("id")) == user_input[CONF_STATION_ID])
            return await self._pick_station(chosen)
        return self.async_show_form(
            step_id="station",
            data_schema=vol.Schema({vol.Required(CONF_STATION_ID): SelectSelector(SelectSelectorConfig(
                options=[parse.station_option(s) for s in self._stations]))}),
        )

    async def _pick_station(self, station: dict[str, Any]) -> ConfigFlowResult:
        self._station = station
        try:
            self._inverters = await self._client.inverters(str(station.get("id")))
        except PortalError as err:
            self._portal_message = str(err)
            return self.async_abort(reason="cannot_connect")
        if not self._inverters:
            return self.async_abort(reason="no_inverters")
        if len(self._inverters) == 1:
            return await self._create(self._inverters[0])
        return await self.async_step_inverter()

    async def async_step_inverter(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            chosen = next(i for i in self._inverters if str(i.get("id")) == user_input[CONF_INVERTER_ID])
            return await self._create(chosen)
        return self.async_show_form(
            step_id="inverter",
            data_schema=vol.Schema({vol.Required(CONF_INVERTER_ID): SelectSelector(SelectSelectorConfig(
                options=[parse.inverter_option(i) for i in self._inverters]))}),
        )

    async def _create(self, inverter: dict[str, Any]) -> ConfigFlowResult:
        inverter_id = str(inverter.get("id"))
        await self.async_set_unique_id(inverter_id)
        self._abort_if_unique_id_configured()
        station = self._station or {}
        self._title = str(station.get("stationName") or inverter.get("sn") or "Solis")
        self._data = {
            CONF_USERNAME: self._username,
            CONF_PASSWORD: self._password,
            CONF_STATION_ID: str(station.get("id")),
            CONF_INVERTER_ID: inverter_id,
            CONF_INVERTER_SN: str(inverter.get("sn") or ""),
            CONF_PREFIX: self._prefix,
        }
        return await self.async_step_statistics()

    async def async_step_statistics(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Last step of every set-up: ask before anything is reported.

        The box is unticked. The answer is stored in the options, where the
        Configure dialog keeps the same setting, so it can be changed there.
        """
        if user_input is not None:
            return self.async_create_entry(
                title=self._title,
                data=self._data,
                options={CONF_SEND_STATISTICS: bool(user_input.get(CONF_SEND_STATISTICS, False))},
            )
        return self.async_show_form(
            step_id="statistics",
            data_schema=vol.Schema({
                vol.Required(CONF_SEND_STATISTICS, default=False): BooleanSelector(),
            }),
            description_placeholders=STATS_PLACEHOLDERS,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        self._username = entry_data.get(CONF_USERNAME, "")
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = await self._login(user_input[CONF_USERNAME].strip(), user_input[CONF_PASSWORD])
            if not errors:
                return self.async_update_reload_and_abort(
                    self._get_reauth_entry(),
                    data_updates={CONF_USERNAME: self._username, CONF_PASSWORD: self._password},
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({
                vol.Required(CONF_USERNAME, default=self._username): str,
                vol.Required(CONF_PASSWORD): _PASSWORD,
            }),
            errors=errors,
            description_placeholders={"portal_message": self._portal_message},
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> SolisWebcontrolOptionsFlow:
        return SolisWebcontrolOptionsFlow()


def cloud_control_key(hass, inverter_sn: str) -> tuple[str, str] | None:
    """The key id and secret the Solis Cloud Control integration holds for
    this inverter (or its only key, where it has one entry), for a one-time
    copy; None when it has none."""
    entries = [e for e in hass.config_entries.async_entries(CLOUD_CONTROL_DOMAIN)
               if e.data.get("api_key") and e.data.get("api_token")]
    match = [e for e in entries if inverter_sn and str(e.data.get("inverter_sn", "")) == inverter_sn]
    chosen = match[0] if match else (entries[0] if len(entries) == 1 else None)
    if chosen is None:
        return None
    return str(chosen.data["api_key"]).strip(), str(chosen.data["api_token"]).strip()


async def check_api_key(hass, key_id: str, secret: str, inverter_sn: str) -> tuple[str | None, str]:
    """An error key and the API's message, or (None, "") when the key reads
    the inverter and the inverter has six time slots (TOU v2)."""
    from .openapi import InverterOffline, OpenApiError, SolisOpenApi
    from .slots import TOU_MODE, TOU_V2, same

    if not inverter_sn:
        return "api_no_serial", ""
    api = SolisOpenApi(async_get_clientsession(hass), key_id, secret, inverter_sn)
    try:
        mode = await api.read(TOU_MODE)
    except InverterOffline as err:
        return "api_offline", str(err)
    except OpenApiError as err:
        return "api_refused", str(err)
    if not same(mode, TOU_V2):
        return "api_no_tou_v2", f"cid {TOU_MODE} = {mode}"
    return None, ""


class SolisWebcontrolOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        # Imported here: stats.py pulls in more of Home Assistant.
        from .stats import stats_enabled

        entry = self.config_entry
        errors: dict[str, str] = {}
        api_message = ""
        if user_input is not None:
            user_input = dict(user_input)
            key_id = str(user_input.pop(CONF_API_KEY_ID, "") or "").strip()
            secret = str(user_input.pop(CONF_API_SECRET, "") or "").strip()
            if user_input.pop(CONF_COPY_CLOUD_CONTROL_KEY, False):
                copied = cloud_control_key(self.hass, entry.data.get(CONF_INVERTER_SN, ""))
                if copied is None:
                    errors["base"] = "cloud_control_key_missing"
                else:
                    key_id, secret = copied
            options = {**entry.options, **user_input}
            if errors:
                pass   # nothing to copy: shown again as it was
            elif not key_id:
                # No key: Real-time Control, and the key is forgotten.
                options.pop(CONF_API_KEY_ID, None)
                options.pop(CONF_API_SECRET, None)
            else:
                if not secret and key_id == entry.options.get(CONF_API_KEY_ID):
                    secret = entry.options.get(CONF_API_SECRET, "")   # left empty: kept as it was
                if not secret:
                    errors[CONF_API_SECRET] = "api_secret_missing"
                elif key_id != entry.options.get(CONF_API_KEY_ID) or secret != entry.options.get(CONF_API_SECRET):
                    error, api_message = await check_api_key(self.hass, key_id, secret,
                                                             entry.data.get(CONF_INVERTER_SN, ""))
                    if error:
                        errors["base"] = error
                options[CONF_API_KEY_ID], options[CONF_API_SECRET] = key_id, secret
        if user_input is not None and not errors:
            if stats_enabled(entry) and not options.get(CONF_SEND_STATISTICS):
                # Switched off: the server marks the installation as stopped.
                from .stats import async_forget_install

                await async_forget_install(self.hass, entry, DOMAIN)
            if options.get(CONF_DASHBOARD) or entry.options.get(CONF_DASHBOARD):
                # Saving with the box ticked builds the dashboard again, and
                # unticking it takes the plant off. Imported here: only this
                # branch needs Lovelace.
                from . import dashboard

                if options == dict(entry.options):
                    # Nothing changed, so no reload follows: built now.
                    await dashboard.async_apply_safely(self.hass)
                else:
                    # Built by the set-up that follows the reload, when the
                    # entities are what the new options make them.
                    dashboard.async_request(self.hass, entry.entry_id)
            return self.async_create_entry(data=options)
        cur = {**entry.data, **entry.options}
        if user_input is not None:
            cur.update(user_input)
        copy_box = {}
        if cloud_control_key(self.hass, entry.data.get(CONF_INVERTER_SN, "")) is not None:
            # Offered only where there is a key to copy; never stored.
            copy_box = {vol.Optional(CONF_COPY_CLOUD_CONTROL_KEY, default=False): BooleanSelector()}
        return self.async_show_form(
            step_id="init",
            errors=errors,
            data_schema=vol.Schema({
                vol.Required(CONF_SCAN_INTERVAL, default=int(cur.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_S))):
                    NumberSelector(NumberSelectorConfig(min=MIN_SCAN_INTERVAL_S, max=900, step=10,
                                                        mode=NumberSelectorMode.BOX, unit_of_measurement="s")),
                vol.Required(CONF_DASHBOARD, default=bool(cur.get(CONF_DASHBOARD, True))): BooleanSelector(),
                vol.Required(CONF_SEND_STATISTICS,
                             default=stats_enabled(entry)): BooleanSelector(),
                vol.Optional(CONF_API_KEY_ID,
                             description={"suggested_value": entry.options.get(CONF_API_KEY_ID, "")}): str,
                # Never shown back: left empty, the stored secret is kept.
                vol.Optional(CONF_API_SECRET): _PASSWORD,
                **copy_box,
                vol.Required(CONF_CONTROL_METHOD, default=cur.get(CONF_CONTROL_METHOD, METHOD_SLOTS)):
                    SelectSelector(SelectSelectorConfig(options=[METHOD_SLOTS, METHOD_REALTIME],
                                                        translation_key=CONF_CONTROL_METHOD)),
            }),
            description_placeholders={**STATS_PLACEHOLDERS, "api_message": api_message},
        )
