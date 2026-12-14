"""Constants for the SwitchBot Ledger integration."""

from __future__ import annotations

import logging
from typing import Final

DOMAIN: Final = "switchbot_ledger"
SWITCHBOT_DOMAIN: Final = "switchbot"
LOGGER = logging.getLogger(__package__)

CONF_LOCK_ENTRY_ID: Final = "lock_entry_id"
CONF_ADDRESS: Final = "address"
CONF_KEYPAD_ADDRESS: Final = "keypad_address"

# sensor_type values in the core switchbot config entry that own an event log.
LOCK_SENSOR_TYPES: Final = {
    "lock",
    "lock_lite",
    "lock_pro",
    "lock_pro_wifi",
    "lock_ultra",
    "lock_ultra_max",
    "lock_vision",
    "lock_vision_pro",
}

# Service-data type byte of the classic Keypad / Keypad Touch advertisement.
KEYPAD_TYPE_BYTES: Final = (0x79, 0x59)  # "y", "Y"
SWITCHBOT_MFR_ID: Final = 2409
SWITCHBOT_SERVICE_UUIDS: Final = (
    "0000fd3d-0000-1000-8000-00805f9b34fb",
    "00000d00-0000-1000-8000-00805f9b34fb",
)

EVENT_UNLOCK: Final = "unlock"
EVENT_LOCK: Final = "lock"
