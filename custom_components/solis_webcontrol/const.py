"""Constants for Solis Webcontrol."""

from __future__ import annotations

DOMAIN = "solis_webcontrol"

# Config keys
CONF_USERNAME = "username"
CONF_PASSWORD = "password"            # kept in the entry: the portal hands out no refresh token
CONF_STATION_ID = "station_id"
CONF_INVERTER_ID = "inverter_id"
CONF_INVERTER_SN = "inverter_sn"
CONF_PREFIX = "prefix"                # entity prefix, the one EMS Steward reads
CONF_SCAN_INTERVAL = "scan_interval"
# The official SolisCloud API (openapi.py), optional: the owner's key from
# SolisCloud's API management, for battery control through time slots.
CONF_API_KEY_ID = "api_key_id"
CONF_API_SECRET = "api_secret"
CONF_CONTROL_METHOD = "control_method"
# A box in Configure, never stored: copies the key once from the Solis Cloud
# Control integration (another integration for the same official API).
CONF_COPY_CLOUD_CONTROL_KEY = "copy_cloud_control_key"
CLOUD_CONTROL_DOMAIN = "solis_cloud_control"
METHOD_SLOTS = "slots"          # the inverter's slot 6 through the official API (slots.py)
METHOD_REALTIME = "realtime"    # the portal's Real-time Control (control.py)

DEFAULT_PREFIX = "solis"
DEFAULT_SCAN_INTERVAL_S = 60
MIN_SCAN_INTERVAL_S = 30
# After a failed poll the next one waits longer, doubling up to this, so a
# portal that is down or refusing is not hammered.
MAX_BACKOFF_S = 900

# The logger reports about every five minutes. A sample the portal has not
# renewed for this long makes the power sensors unavailable, so EMS reads a
# dead link as stale and not as a house standing still.
STALE_AFTER_S = 1200

# The SolisCloud web portal (PROTOCOL.md). These are what the portal's own
# JavaScript sends; the signing key is the one every browser gets.
PORTAL_BASE = "https://www.soliscloud.com/api"
PORTAL_KEY_ID = "2424"
PORTAL_VERSION = "5.3.141"
PORTAL_LANGUAGE = "2"   # English: the portal's messages end up in logs and entities

# Battery control (control.py), through the portal's Real-time Control.
# Off until switch.<prefix>_control_enabled is on.
DURATION_H = 1          # a command stands this long without a renewal
RENEW_S = 2400          # a standing command is saved again after this long
DEADBAND_W = 200        # a new setpoint closer than this to the standing one is not sent
HOLD_BELOW_W = 150      # a charge below this is a hold (EMS's 100 W token): Standby
RATED_FALLBACK_W = 12000

# The dashboard (dashboard.py): on by default, built at the first set-up and
# whenever the option is saved ticked; unticking it takes the plant off.
NAME = "Solis Webcontrol"
CONF_DASHBOARD = "dashboard"
# Must match OPTION_KEY in stats.py; here so config_flow need not import it.
CONF_SEND_STATISTICS = "send_statistics"
DASHBOARD_PENDING = f"{DOMAIN}_dashboard_pending"
# The house card (www/solis-house-card.js), served by the integration.
CARD_URL = f"/{DOMAIN}/solis-house-card.js"
CARD_FILE = "solis-house-card.js"
