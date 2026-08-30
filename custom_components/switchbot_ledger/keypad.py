"""Passive discovery of SwitchBot keypads from their advertisements."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .const import KEYPAD_TYPE_BYTES, SWITCHBOT_MFR_ID, SWITCHBOT_SERVICE_UUIDS

BATTERY_BYTE = 2


@dataclass(frozen=True, kw_only=True)
class KeypadInfo:
    """A keypad seen over BLE."""

    address: str
    battery: int | None


def _service_data(service_info: bluetooth.BluetoothServiceInfoBleak) -> bytes | None:
    """Return the SwitchBot service data payload, if this is a SwitchBot advert."""
    for uuid in SWITCHBOT_SERVICE_UUIDS:
        if (data := service_info.service_data.get(uuid)) is not None:
            return data
    return None


def parse_keypad(service_info: bluetooth.BluetoothServiceInfoBleak) -> KeypadInfo | None:
    """Return keypad details if this advertisement belongs to a keypad.

    The classic Keypad and the Keypad Touch both advertise under service-data
    type "y"/"Y" with the SwitchBot manufacturer id. Battery lives in the low
    seven bits of the third service-data byte.
    """
    if SWITCHBOT_MFR_ID not in service_info.manufacturer_data:
        return None
    data = _service_data(service_info)
    if data is None or len(data) <= BATTERY_BYTE:
        return None
    if data[0] not in KEYPAD_TYPE_BYTES:
        return None
    return KeypadInfo(
        address=service_info.address,
        battery=data[BATTERY_BYTE] & 0b01111111,
    )


def discovered_keypads(hass: HomeAssistant) -> dict[str, KeypadInfo]:
    """Return every keypad any Bluetooth receiver has seen recently."""
    found: dict[str, KeypadInfo] = {}
    for service_info in bluetooth.async_discovered_service_info(hass, connectable=False):
        if (keypad := parse_keypad(service_info)) is not None:
            found[keypad.address] = keypad
    return found
