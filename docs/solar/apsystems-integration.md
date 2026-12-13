# APsystems EZ1 (APsystems integration)

Found by **Look for plug-in solar** (Inverters tab) · platform `apsystems` · reader `EntityMeterSource` (`meter_sources.py`) · presets from
`core/meters.integration_meters`.

**Models:** EZ1 models with the local API, through Home Assistant's own **APsystems** integration (local; the EZ1 in Local
Mode). Use this way in if the integration is already set up; otherwise [HomePower's own EZ1 reader](apsystems-ez1.md) needs
nothing else installed. Use one or the other, not both, or the solar is counted twice.

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `solar_w` | The sensor whose unique id is `<device id>_total_power` (W) | W or kW, per its unit. | Solar from another inverter (`solar_ext_w`), as for every meter. |
| Output limit | The number `<device id>_output_limit` (W) | Kept within the number's own min / max and step. | [Limiting plug-in solar output](limiting-output.md). |

See also: [the list of plug-in solar](README.md).
