# Zendure SolarFlow with no battery pack (local API)

Kind `zendure_solarflow_solar` · reader `ZendureSolarSource` (`meter_sources.py`) · client `drivers/zendure.ZendureSolarClient`
· connection: **local HTTP API** (port 80, no account, no cloud) · read with the batteries, every cycle.

**Models:** a SolarFlow 800 or 800 Pro used as the inverter of a plug-in solar kit on its own, with no battery pack yet (packs
can be added later). Zendure sells no microinverter without a battery; these are the ones that work without one.

Switch its local API on first: in the Zendure app add **HEMS** for the device, then leave HEMS again (newer firmware keeps
the local API off until then). The API is Zendure's own zenSDK documentation (read for the protocol only).

**With a battery pack it is a battery**, not plug-in solar: add it under Inverters > *With a battery*
([the SolarFlow as a battery](../batteries/zendure-solarflow.md)). This reader refuses one that reports a pack (`packNum`
above 0, or anything in `packData`), as its output would count the battery's power as solar. **Not verified on hardware:**
what a SolarFlow reports with no pack is from Zendure's documentation; use **Test** in its form first.

## Readings

One request per cycle, `GET /properties/report`.

| HomePower field | Taken from | Checks and scaling | Used for |
|---|---|---|---|
| `solar_w` (channel `pv`) | `outputHomePower` (W, what it gives the house), else `solarInputPower` | A pack reported → a failed read, with why. | Its card (Inverters tab); solar from another inverter (`solar_ext_w`): the house figure, solar used, forecast against what came, room for solar, diversion, reports. |
| `panels_w` | `solarInputPower` (W) | — | Its card's details (its panels, before its own use). |
| `model` | `product` | "Zendure " in front. | Its card's details. |
| `serial` | `sn` | — | Its card's details; every write. |

A SolarFlow that does not answer is asked again after 30 s, then less often (5 minutes at most), as an EZ1 is; with the sun
down it is read as asleep, not gone.

## Found again at a new address

A SolarFlow announces itself on the network (mDNS `_zendure._tcp`, named `Zendure-<model>-<MAC>`). One HomePower reads as
plug-in solar is never offered as a battery: announced at its saved address it learns its MAC; announced from another
address with that MAC (or with its serial, learnt from its readings), its address is updated by itself (#503). Another
device announced at its old address is not taken for it. Its MAC and serial are kept through an edit of its form, unless its
address is changed there by hand.

## Output limit

Only with **Limit plug-in solar output** on in Settings ([how it decides](limiting-output.md)).

| Wanted | Request |
|---|---|
| Read the limit | `outputLimit` (W) from `/properties/report`; its range 0 to `inverseMaxPower` (800 W when it does not say) |
| Set the limit | `POST /properties/write` `{"sn", "properties": {"outputLimit": W, "smartMode": 1}}`: `smartMode` 1 keeps it in working memory, never its flash |

## Through Zendure-HA

A SolarFlow set up in Zendure's own Home Assistant integration (platform `zendure_ha`) is offered by **Look for plug-in solar**
when its *Battery Count* sensor (`<device>_pack_num`) reads 0: its *Solar Input Power* sensor (`<device>_solar_input_power`)
is the solar. One whose count is above 0, or not known, is not offered (it is a battery). Its output limit is not offered
there: Zendure-HA may write it to the device's flash, which frequent changes would wear out; add it by its address above
for that.

See also: [the list of plug-in solar](README.md).
