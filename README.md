# SwitchBot Ledger

[![hacs][hacs-badge]][hacs]

A companion to Home Assistant's **SwitchBot Bluetooth** integration that reports
**how** your lock was operated — keypad, the lock's button, by hand, or a remote
command — by reading the event log stored on the lock itself. Also exposes the
battery level of a SwitchBot keypad.

Entirely local. It does not replace, patch or fork the core integration, and
declares no Python requirements of its own.

## Requirements

- The core **SwitchBot Bluetooth** integration, already set up with your lock.
- A Bluetooth adapter or ESPHome Bluetooth proxy in range of the lock.
- For keypad battery, a receiver in range of the keypad as well.

## Installation

### HACS

1. HACS → **⋮** → **Custom repositories**
2. Add `https://github.com/marl1w/switchbot-ledger-ha`, category **Integration**
3. Install **SwitchBot Ledger**, then restart Home Assistant

### Manual

Copy `custom_components/switchbot_ledger` into your `config/custom_components`
directory and restart Home Assistant.

## Setup

**Settings → Devices & Services → Add Integration → SwitchBot Ledger**

Pick the lock you want to extend, then the keypad on that door if one is in
range. Repeat once per lock.

The keypad can be chosen or changed later from the integration's **Configure**
button — useful if the keypad was out of Bluetooth range at setup time.

Each lock gets one device of its own, holding every entity below. Nothing is
added to the device the core SwitchBot integration created, so changes on that
side cannot disturb these entities.

## What you get

An **Operation** event entity, firing `lock` and `unlock` with these
attributes:

| attribute | values |
|---|---|
| `source` | `keypad`, `lock_button`, `manual`, `remote`, `unknown_0x??` |
| `credential` | `pin`, `nfc`, `fingerprint`, or `null` |
| `slot` | credential index, as ordered in the SwitchBot app |
| `keypad_id` | identifies the keypad, when more than one is paired |
| `timestamp` | the lock's own timestamp for the event (UTC) |

Sensors for the most recent operation, so it can be shown on a dashboard
without writing a template:

| entity | example |
|---|---|
| Last operation | `unlock` |
| Last operation source | `keypad` |
| Last operation credential | `fingerprint` |
| Last operation slot | `12` |
| Last operation time | timestamp |

Plus a **Keypad battery** sensor for the selected keypad.

```yaml
automation:
  - triggers:
      - trigger: state
        entity_id: event.front_door_operation
    conditions:
      - condition: template
        value_template: "{{ trigger.to_state.attributes.source == 'keypad' }}"
    actions:
      - action: notify.mobile_app
        data:
          message: >
            Front door unlocked with
            {{ trigger.to_state.attributes.credential }}
```

## Supported models

Developed and verified against the **Lock Ultra**. Lock, Lock Lite, Lock Pro,
Lock Pro Wi-Fi, Lock Vision and Lock Vision Pro are accepted but untested — an
unrecognised value is reported as `unknown_0x??` rather than mislabelled.

## Known limits

Rejected credentials and auto-lock are not written to the lock's log, and a
physical key cannot be told apart from the inside thumbturn. These are
properties of the lock, not of this integration —
see [docs/protocol.md](docs/protocol.md).

## Documentation

- [The lock log protocol](docs/protocol.md)
- [How this was decoded](docs/findings.md)

## License

MIT

[hacs]: https://github.com/hacs/integration
[hacs-badge]: https://img.shields.io/badge/HACS-Custom-41BDF5.svg
