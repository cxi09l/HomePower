# Zendure SolarFlow

Profile `zendure_solarflow` · driver `zendure` · connection: **local HTTP API** (port 80, no account, no cloud).

Zendure's zenSDK local API: `GET /properties/report`, `POST /properties/write`. Switch HEMS off in the Zendure app first.

**Not verified on hardware by HomePower yet:** run Test control before relying on it. The register map / API is from the vendor's documentation and the integrations named below (read for the protocol only, no code taken).

## Readings

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `soc` | `electricLevel` (%) | — | Battery card, `… charge` sensor, planning, reserve guards, Test control. |
| `power_w` | `outputPackPower` − `packInputPower` (W) | + charging. | Battery card, `… power` sensor, own energy counters, Test control, zero-import. |
| `ac_w` | `outputHomePower` − `gridInputPower` (W) | + into the house. | The house figure (`core/models.battery_ac_w`). |
| `pv_w` | `solarInputPower` (W) | — | `… solar power` sensor, solar used. |
| `temp_c` | `hyperTmp` (0.1 K) | To °C. | Battery temperature (cold-weather checks, health trend). |
| `mode, set_power_w` | `acMode`, `inputLimit`, `outputLimit` | Auto unless HomePower set it. | Compared with what HomePower wants, to decide whether to send again. |

The battery's sheet (the cog on its card) lists every value read, named as in the vendor's own integration, with units.

## Identity (probe)

| Item | Taken from |
|---|---|
| Model | `product` |
| Serial | `sn` |
| Max charge / discharge | `chargeMaxLimit` / `inverseMaxPower` (W) |
| Lowest charge | `minSoc` (0.1 %) |

## Control

| Wanted | What HomePower sends |
|---|---|
| Charge at P W | `acMode` 1, `inputLimit` P, `smartMode` 1 (working memory, not flash). |
| Discharge at P W | `acMode` 2, `outputLimit` P, `smartMode` 1. |
| Hold | `acMode` 2 at 0 W. |
| Auto | The mode and limits it had, `smartMode` 0. |

The AC mode changed back, or a limit HomePower set put to 0, means HEMS is on: the next command says so. A limit merely trimmed to the device's own maximum is not that.

HomePower keeps the mode and limits the SolarFlow had across a restart; after a restart while held the device is read as it is (not as Auto), so it is handed back.

See also: [the list of batteries](README.md), [`docs/DESIGN.md`](../DESIGN.md).
