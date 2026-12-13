# Any other kit (Home Assistant entities)

Kind `entities` · reader `EntityMeterSource` (`meter_sources.py`).

**Models:** any plug-in solar kit. The simplest way in, for every make (TSUNESS, UKSOL, Perlight, PatioSun, Deye, Growatt and
the rest): plug the kit into a **smart plug that measures power** (a Shelly Plug, a Tapo, a Zigbee plug) and pick that plug's
power sensor. Or pick any sensor another integration gives for the inverter's output.

On the Inverters tab click **Add plug-in solar**, choose *Other meter or solar inverter (Home Assistant sensors)* and pick its
output sensor.

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `solar_w` | The sensor you pick (W or kW; a kWh counter works too, a little slower) | Per its unit; a plug that reads the other way round can be ticked Reverse. | Solar from another inverter (`solar_ext_w`), as for every meter. |
| Output limit (optional) | A `number` or `input_number` entity you pick: *Output limit of that solar inverter* | In W or kW per its unit; in % it needs *Its most output* (W). Kept within the entity's own min / max and step. | [Limiting plug-in solar output](limiting-output.md). |

Pick only a limit the inverter keeps in working memory. A limit written to the inverter's flash or EEPROM on every change would
wear it out: HomePower changes it at most once every half minute, but that is still many writes a day.

A smart plug can switch the kit off, but HomePower never does that: it only lowers a limit.

See also: [the list of plug-in solar](README.md).
