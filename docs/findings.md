# How this was decoded

The field meanings in [protocol.md](protocol.md) were established empirically,
against a real Lock Ultra, in August 2026. This note records the method and the
corrections it produced, so the reasoning can be checked rather than trusted.

## Method

A first read of 45 historical records showed a stable 14-byte structure with a
small alphabet of values, but nothing that identified them. Two rounds of ground
truth followed.

**Round one** compared five historical records against the SwitchBot app's own
*Logs* screen. That fixed the credential fields — two different fingerprints
were visible as two different slot bytes — and revealed that remote commands
issued by Home Assistant are distinguishable from human operations.

**Round two** was a controlled test: twelve operations performed in a known
order, covering every unlock method available on the door, then aligned against
the raw bytes.

| # | action | resolved |
|---|---|---|
| 1 | unlock with a PIN | `type = 0x01` |
| 2 | lock from the keypad | keypad lock records carry no credential |
| 3 | unlock with a fingerprint | control — reproduced `type = 0x03` |
| 4 | lock from the keypad | control |
| 5 | two wrong PINs | **nothing logged** |
| 6 | unlock with the physical key | `device = 0x10` |
| 7 | lock with the lock's button | `device = 0x16` |
| 8 | unlock with the inside thumbturn | `device = 0x10` — same as the key |
| 9 | lock from Apple Home | `device = 0x00` |
| 10 | unlock from Apple Home | `device = 0x00`, `result = 0x40` |
| 11 | lock from Apple Home | control |
| 12 | unlock with an NFC card | `type = 0x02` |

Every record produced by the test was accounted for, and the 47-second silence
where step 5 should have been is what establishes that failures are not logged.

## Corrections this produced

Two readings that looked plausible from historical data alone turned out to be
wrong, and both would have caused real misbehaviour:

**Phase is not a source.** The `1` and `2` values look like two different
actors, and the only prior implementation labels them `KEYPAD` and `MANUAL`.
They are the same event written twice, four seconds apart. Reporting them
separately would announce a phantom key-in-the-door event alongside every single
keypad unlock.

**Phase 3 is the door, not the lock state.** It reads naturally as
unlocked/locked, and the timings fit — until an open/close pair appears while
the door is already unlocked by a remote command, with no lock operation
anywhere near it. Read as a door sensor, the whole history makes sense,
including open/close pairs while the door is *locked*, which is someone leaving
via the inside handle.

A second lock confirmed a third correction: the byte before the credential type,
constant at `0xde` across hundreds of records on one lock, is `0xb0` on another.
It is not a marker — it identifies the keypad.

## Prior art

[ha-switchbot-lock-logs](https://github.com/hacker-home-chile/ha-switchbot-lock-logs)
found the two log opcodes and the general record shape, which is the hard part,
and its architecture — react to the lock, then read — is the right one.

This integration differs in two ways. Its `LockLogSource` and `LockLogAction`
enums do not match observed behaviour: `action` is documented as `0`–`4` where
the real values are `0x00`, `0x80`, `0x0f` and `0x16`, and `source` `2` is
labelled `MANUAL` where it is the verification half of another event. And it
ships a forked `PySwitchbot` pinned in its manifest, which replaces the version
Home Assistant core pins with one predating several device families. This
integration uses the stock library and declares no requirements at all.
