# Enphase IQ microinverters (Enphase Envoy integration)

Found by **Look for plug-in solar** (Inverters tab) · platform `enphase_envoy` · reader `EntityMeterSource` (`meter_sources.py`) · presets from
`core/meters.integration_meters`.

**Models:** any Enphase IQ microinverter system behind an Envoy or IQ Gateway, through Home Assistant's own **Enphase Envoy**
integration (local).

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `solar_w` | The sensor whose unique id is `<envoy serial>_production`: the system's power now (W) | W or kW, per its unit; the daily and lifetime counters are not taken. | Solar from another inverter (`solar_ext_w`), as for every meter. |
| Output limit | — | Not offered: the Envoy has no output limit Home Assistant can set. | — |

See also: [the list of plug-in solar](README.md).
