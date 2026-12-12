# FoxESS H1 / H3

Profile `foxess_h1` · Profile `foxess_h3` · driver `foxess` · connection: **local Modbus TCP** (LAN port, port 502, unit id 247).

FoxESS's Modbus protocol for H1 / H3, as the foxess_modbus integration defines it. The profile picks the single- or three-phase map.

**Not verified on hardware by HomePower yet:** run Test control before relying on it. The register map / API is from the vendor's documentation and the integrations named below (read for the protocol only, no code taken).

## Readings

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `soc` | 31024 (H1) / 31038 (H3), % | — | Battery card, `… charge` sensor, planning, reserve guards, Test control. |
| `power_w` | 31022 / 31036 (s16, W, + discharging) | Turned round. | Battery card, `… power` sensor, own energy counters, Test control, zero-import. |

The battery's sheet (the cog on its card) lists every value read, named as in the vendor's own integration, with units.

## Identity (probe)

| Item | Taken from |
|---|---|
| Model | The family chosen (H1 or H3) |
| Capacity, limits | Entered by you |

## Control

| Wanted | What HomePower sends |
|---|---|
| Charge / Discharge at P W | 44001 = 300 s timeout, 44002 = ∓P (+ out), 44000 = 1 (remote control on). |
| Hold | The same at 0 W. |
| Auto | 44000 = 0. |

See also: [the list of batteries](README.md), [`docs/DESIGN.md`](../DESIGN.md).
