"""Config flow for SwitchBot Ledger.

One entry per lock: the user picks which lock from the core SwitchBot
integration to extend, then optionally which keypad belongs to that door. The
keypad association has to be asked for — the lock's log identifies a keypad by a
short id assigned at pairing, which cannot be resolved to a BLE address.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback

from .const import (
    CONF_ADDRESS,
    CONF_KEYPAD_ADDRESS,
    CONF_LOCK_ENTRY_ID,
    DOMAIN,
    LOCK_SENSOR_TYPES,
    SWITCHBOT_DOMAIN,
)
from .keypad import discovered_keypads

NONE_OPTION = "none"


def _keypad_choices(hass, current: str | None) -> dict[str, str]:
    """Return the selectable keypads, keeping the configured one listed.

    A keypad that is out of Bluetooth range would otherwise vanish from the
    list, and picking anything else would silently unconfigure it.
    """
    choices = {NONE_OPTION: "No keypad on this door"}
    for address, keypad in discovered_keypads(hass).items():
        choices[address] = f"{address} ({keypad.battery}%)"
    if current is not None and current not in choices:
        choices[current] = f"{current} (not currently in range)"
    return choices


class SwitchbotLedgerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Walk the user through one lock at a time."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SwitchbotLedgerOptionsFlow:
        """Allow the keypad to be chosen or changed after setup."""
        return SwitchbotLedgerOptionsFlow()

    def __init__(self) -> None:
        """Initialise the flow."""
        self._lock_entry: ConfigEntry | None = None

    def _available_locks(self) -> dict[str, str]:
        """Return selectable switchbot lock entries, keyed by entry id."""
        configured = {
            entry.data.get(CONF_ADDRESS) for entry in self._async_current_entries()
        }
        return {
            entry.entry_id: entry.title
            for entry in self.hass.config_entries.async_entries(SWITCHBOT_DOMAIN)
            if entry.data.get("sensor_type") in LOCK_SENSOR_TYPES
            and entry.data.get(CONF_ADDRESS) not in configured
        }

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick which SwitchBot lock to extend."""
        locks = self._available_locks()
        if not locks:
            return self.async_abort(reason="no_locks")

        if user_input is not None:
            self._lock_entry = self.hass.config_entries.async_get_entry(
                user_input[CONF_LOCK_ENTRY_ID]
            )
            if self._lock_entry is None:
                return self.async_abort(reason="lock_gone")
            await self.async_set_unique_id(self._lock_entry.data[CONF_ADDRESS])
            self._abort_if_unique_id_configured()
            return await self.async_step_keypad()

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_LOCK_ENTRY_ID): vol.In(locks)}),
        )

    async def async_step_keypad(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pick the keypad on this door, if one is in Bluetooth range."""
        assert self._lock_entry is not None

        choices = _keypad_choices(self.hass, None)
        if len(choices) == 1:  # only "no keypad" — nothing in range to offer
            return self._create(keypad_address=None)

        if user_input is not None:
            choice = user_input[CONF_KEYPAD_ADDRESS]
            return self._create(keypad_address=None if choice == NONE_OPTION else choice)

        return self.async_show_form(
            step_id="keypad",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_KEYPAD_ADDRESS, default=NONE_OPTION): vol.In(
                        choices
                    )
                }
            ),
        )

    def _create(self, keypad_address: str | None) -> ConfigFlowResult:
        """Create the entry for the selected lock."""
        assert self._lock_entry is not None
        return self.async_create_entry(
            title=self._lock_entry.title,
            data={
                CONF_LOCK_ENTRY_ID: self._lock_entry.entry_id,
                CONF_ADDRESS: self._lock_entry.data[CONF_ADDRESS],
                CONF_KEYPAD_ADDRESS: keypad_address,
            },
        )


class SwitchbotLedgerOptionsFlow(OptionsFlowWithReload):
    """Change which keypad belongs to this door, after initial setup."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the keypad picker, preselecting the current choice."""
        current = self.config_entry.options.get(
            CONF_KEYPAD_ADDRESS, self.config_entry.data.get(CONF_KEYPAD_ADDRESS)
        )

        if user_input is not None:
            choice = user_input[CONF_KEYPAD_ADDRESS]
            return self.async_create_entry(
                data={
                    CONF_KEYPAD_ADDRESS: None if choice == NONE_OPTION else choice
                }
            )

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_KEYPAD_ADDRESS, default=current or NONE_OPTION
                    ): vol.In(_keypad_choices(self.hass, current))
                }
            ),
        )
