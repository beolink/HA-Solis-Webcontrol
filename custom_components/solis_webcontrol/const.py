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
CONF_CID_MAP = "cid_map"              # which control map the inverter takes (control.py)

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

# Battery control (control.py). Off until switch.<prefix>_control_enabled is on.
WINDOW_S = 600          # a command stands this long without a renewal
REFRESH_S = 300         # a standing command is written again this often
RATED_FALLBACK_W = 12000

CID_MAP_TOU_V2 = "tou_v2"     # six slots, one cid per value (HMI 4B00 and later)
CID_MAP_NONE = "none"         # control refused: no map confirmed for this inverter
CID_MAPS = [CID_MAP_TOU_V2, CID_MAP_NONE]
DEFAULT_CID_MAP = CID_MAP_NONE

# The dashboard (dashboard.py): built when the option is ticked and saved.
NAME = "Solis Webcontrol"
CONF_DASHBOARD = "dashboard"
DASHBOARD_PENDING = f"{DOMAIN}_dashboard_pending"
# The house card (www/solis-house-card.js), served by the integration.
CARD_URL = f"/{DOMAIN}/solis-house-card.js"
CARD_FILE = "solis-house-card.js"
