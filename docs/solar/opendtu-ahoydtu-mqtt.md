# OpenDTU or AhoyDTU over MQTT

Found by **Look for plug-in solar** (Inverters tab) · platform `mqtt` · reader `EntityMeterSource` (`meter_sources.py`) · presets from
`core/meters.integration_meters`.

**Models:** Hoymiles HM, HMS and HMT microinverters on an **OpenDTU** or an **AhoyDTU** that sends to Home Assistant's MQTT
broker with Home Assistant discovery switched on. Each inverter is its own device and is offered as its own solar inverter.

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `solar_w` | OpenDTU: the sensor whose unique id is `<serial>_ch0_power`; AhoyDTU: `<serial>_ch0_P_AC` (W; channel 0 is the AC side) | The serial must be 8–16 hex digits, so other MQTT devices are never taken; the panel inputs (`_ch1_`, `_ch2_` …) are not counted. | Solar from another inverter (`solar_ext_w`), as for every meter. |
| Output limit | OpenDTU: the number `<serial>_limit_nonpersistent_absolute` (W) | The non-persistent limit only: the persistent one (`…_limit_persistent_…`, EEPROM) is never offered. | [Limiting plug-in solar output](limiting-output.md). |

AhoyDTU's MQTT entities have no limit HomePower uses, so an AhoyDTU inverter is read only. To limit an AhoyDTU inverter, pick a
limit entity by hand in its form (one kept in working memory).

The unique ids are from OpenDTU's `MqttHandleHass.cpp` and AhoyDTU's Home Assistant discovery (`lumapu/ahoy`).

See also: [the list of plug-in solar](README.md), [OpenDTU's own API](hoymiles-opendtu.md).
