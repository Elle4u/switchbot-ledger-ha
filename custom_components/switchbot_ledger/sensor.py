"""Sensors: the lock's last operation, and keypad battery."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from homeassistant.components import bluetooth
from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType

from . import RuntimeData, SwitchbotLedgerConfigEntry
from .keypad import parse_keypad
from .lock_log import LockLogEntry

PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class OperationSensorDescription(SensorEntityDescription):
    """Describes one field of the last recorded operation."""

    value: Callable[[LockLogEntry], StateType | datetime]


# Deliberately not SensorDeviceClass.ENUM: an unrecognised byte is surfaced as
# "unknown_0x??" rather than guessed at, and that would not be a valid option.
OPERATION_SENSORS: tuple[OperationSensorDescription, ...] = (
    OperationSensorDescription(
        key="last_action",
        name="Last operation",
        icon="mdi:lock-clock",
        value=lambda entry: entry.action,
    ),
    OperationSensorDescription(
        key="last_source",
        name="Last operation source",
        icon="mdi:gesture-tap-button",
        value=lambda entry: entry.source,
    ),
    OperationSensorDescription(
        key="last_credential",
        name="Last operation credential",
        icon="mdi:fingerprint",
        value=lambda entry: entry.credential or "none",
    ),
    OperationSensorDescription(
        key="last_slot",
        name="Last operation slot",
        icon="mdi:numeric",
        value=lambda entry: entry.slot,
    ),
    OperationSensorDescription(
        key="last_time",
        name="Last operation time",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda entry: datetime.fromtimestamp(entry.timestamp, UTC),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SwitchbotLedgerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the last-operation sensors and the keypad battery sensor."""
    data = entry.runtime_data
    entities: list[SensorEntity] = [
        LastOperationSensor(data, description) for description in OPERATION_SENSORS
    ]
    if (address := data.keypad_address) is not None:
        entities.append(KeypadBatterySensor(address, data.device_info))
    if data.clock is not None:
        entities.append(ClockSensor(data))
    async_add_entities(entities)


class LastOperationSensor(SensorEntity):
    """One field of the most recent lock or unlock."""

    _attr_has_entity_name = True
    entity_description: OperationSensorDescription

    def __init__(
        self, data: RuntimeData, description: OperationSensorDescription
    ) -> None:
        """Initialise the sensor."""
        self._attr_device_info = data.device_info
        self._watcher = data.watcher
        self.entity_description = description
        self._attr_unique_id = f"{data.watcher.address}-{description.key}"
        if (entry := data.watcher.last_operation) is not None:
            self._attr_native_value = description.value(entry)

    async def async_added_to_hass(self) -> None:
        """Follow subsequent operations."""
        await super().async_added_to_hass()
        self.async_on_remove(self._watcher.add_listener(self._async_handle))

    @callback
    def _async_handle(self, entry: LockLogEntry) -> None:
        """Update from a newly recorded operation."""
        self._attr_native_value = self.entity_description.value(entry)
        self.async_write_ha_state()


class KeypadBatterySensor(SensorEntity):
    """Battery level parsed from the keypad's advertisement.

    Passive only: the keypad broadcasts this, nothing connects to it, so the
    keypad's pairing with its lock is untouched.
    """

    _attr_has_entity_name = True
    _attr_name = "Keypad battery"
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, address: str, device_info: DeviceInfo) -> None:
        """Initialise the sensor for one keypad."""
        self._address = address
        self._attr_unique_id = f"{address}-battery"
        self._attr_device_info = device_info

    async def async_added_to_hass(self) -> None:
        """Seed from the last advertisement seen, then follow new ones."""
        await super().async_added_to_hass()
        if (
            service_info := bluetooth.async_last_service_info(
                self.hass, self._address, connectable=False
            )
        ) is not None and (keypad := parse_keypad(service_info)) is not None:
            self._attr_native_value = keypad.battery

        self.async_on_remove(
            bluetooth.async_register_callback(
                self.hass,
                self._async_advertisement,
                bluetooth.BluetoothCallbackMatcher(
                    address=self._address, connectable=False
                ),
                bluetooth.BluetoothScanningMode.PASSIVE,
            )
        )

    @property
    def available(self) -> bool:
        """Return True while a receiver is still hearing the keypad."""
        return bluetooth.async_address_present(
            self.hass, self._address, connectable=False
        )

    @callback
    def _async_advertisement(
        self,
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Update the battery level from a fresh advertisement."""
        if (keypad := parse_keypad(service_info)) is None:
            return
        self._attr_native_value = keypad.battery
        self.async_write_ha_state()


class ClockSensor(RestoreSensor):
    """Time of the last acknowledged clock write, including before a restart."""

    _attr_has_entity_name = True
    _attr_translation_key = "last_clock_sync"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_should_poll = False

    def __init__(self, data: RuntimeData) -> None:
        self._attr_device_info = data.device_info
        self._attr_unique_id = f"{data.watcher.address}_last_clock_sync"
        assert data.clock is not None
        self._clock = data.clock

    async def async_added_to_hass(self) -> None:
        """Keep the previous acknowledgement until a new one arrives."""
        await super().async_added_to_hass()
        previous = await self.async_get_last_sensor_data()
        if previous and isinstance(previous.native_value, datetime):
            if self._clock.last_success is None:
                self._clock.last_success = previous.native_value
        self._clock.listeners.add(self.async_write_ha_state)
        self.async_on_remove(
            lambda: self._clock.listeners.discard(self.async_write_ha_state)
        )

    @property
    def native_value(self) -> datetime | None:
        """Return the last successful acknowledgement."""
        return self._clock.last_success
