# EcoFlow PowerStream (EcoFlow-Cloud integration)

Found by **Look for plug-in solar** (Inverters tab) · platform `ecoflow_cloud` · reader `EntityMeterSource` (`meter_sources.py`) · presets from
`core/meters.integration_meters`.

**Models:** EcoFlow PowerStream 600 W and 800 W microinverters, through the community **EcoFlow-Cloud** integration
(`tolwi/hassio-ecoflow-cloud`, EcoFlow's cloud). A device whose model reads *PowerStream* is offered.

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `solar_w` | The two sensors whose unique ids end `-20_1.pv1InputWatts` and `-20_1.pv2InputWatts`: the panels' power into each solar input, added up (W; the integration scales EcoFlow's tenths of a watt). Not `-20_1.invOutputWatts`, the AC output, which includes an attached battery's discharge | W or kW, per its unit. DC, before the inverter: a few % above what reaches the house. | Solar from another inverter (`solar_ext_w`), as for every meter. |
| Output limit | — | Not offered. A PowerStream with an EcoFlow battery attached feeds from that battery too, so its output is not only solar. | — |

A PowerStream with a battery attached sends that battery's power through the same AC output, so HomePower reads its solar
inputs instead: the figure is the panels' alone, battery or not.

See also: [the list of plug-in solar](README.md).
