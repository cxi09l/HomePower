# Hoymiles Wi-Fi inverters (Hoymiles Wi-Fi integration)

Found by **Look for plug-in solar** (Inverters tab) · platform `hoymiles_wifi` · reader `EntityMeterSource` (`meter_sources.py`) · presets from
`core/meters.integration_meters`.

**Models:** Hoymiles HMS-…W-…T microinverters with Wi-Fi built in (HMS-800W-2T, a common UK kit inverter, and the rest of the
range), and inverters read through a Hoymiles DTU-WLite or DTU-Pro, through the community **Hoymiles Wi-Fi** integration
(`suaveolent/ha-hoymiles-wifi`, local, no cloud).

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `solar_w` | Each sensor whose unique id ends `_sgs_data[n].active_power` (single-phase) or `_tgs_data[n].active_power` (three-phase), W | One channel per inverter on the DTU; the DTU's own total is not taken (it would count twice). | Solar from another inverter (`solar_ext_w`), as for every meter. |
| Output limit | — | Never offered: the integration's `limit_power_mypower` is written to the inverter's persistent memory, and changing it every half minute would wear it out. | — |

See also: [the list of plug-in solar](README.md).
