# SolaX hybrid

Profile `solax_hybrid` · driver `solax` · connection: **local Modbus TCP** (LAN port or a gateway; port 502, unit id 1).

SolaX's Modbus protocol (Gen4 / Gen5 remote control), as the homeassistant-solax-modbus integration defines it.

**Not verified on hardware by HomePower yet:** run Test control before relying on it. The register map / API is from the vendor's documentation and the integrations named below (read for the protocol only, no code taken).

## Readings

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `soc` | 0x001C (%) | — | Battery card, `… charge` sensor, planning, reserve guards, Test control. |
| `power_w` | 0x0016 (s16, W, + charging) | — | Battery card, `… power` sensor, own energy counters, Test control, zero-import. |
| `temp_c` | 0x0018 (°C) | — | Battery temperature (cold-weather checks, health trend). |
| `pv_w` | 0x000A + 0x000B (W) | — | `… solar power` sensor, solar used. |
| `grid_w` | 0x0046 (s32, W, + export) | Turned round. | Grid figure when the battery is the grid meter. |

The battery's sheet (the cog on its card) lists every value read, named as in the vendor's own integration, with units.

## Identity (probe)

| Item | Taken from |
|---|---|
| Model | "SolaX Hybrid" |
| Capacity, limits | Entered by you |

## Control

| Wanted | What HomePower sends |
|---|---|
| Charge / Discharge at P W | One write at 0x7C: remote control on, power mode, active power ±P, 180 s duration (renewed every minute). |
| Hold | The same at 0 W. |
| Auto | 0x7C block zeroed: remote control off. |

See also: [the list of batteries](README.md), [`docs/DESIGN.md`](../DESIGN.md).
