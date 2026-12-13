# Supported plug-in solar: where each figure comes from

Plug-in solar is a solar inverter with **no battery**: a microinverter on a balcony, shed or garden panel kit. In the UK a kit
of up to 800 W can be plugged into an ordinary socket; elsewhere in Europe 800 W "balcony solar" is common. HomePower adds
each one as a **solar-only inverter**, on the Inverters tab under *Solar only* (in the code, a meter with a solar channel). What it measures is counted as solar from another inverter
(not one of your batteries), so the house figure, solar used, the forecast comparison, room for solar, diversion and the
reports all include it, counted once.

One page per way in. Each page says, for every item of data: where it is read from (API field or entity), how it is checked
and scaled, and where it is used. Where the inverter's output limit can be set, HomePower can also **turn it down while
exporting does harm** (optional, off by default): see [Limiting plug-in solar output](limiting-output.md).

| Inverter | Models | Connection | Output limit |
|---|---|---|---|
| [APsystems EZ1 (local API)](apsystems-ez1.md) | EZ1-M and other EZ1 models with the local API | Local HTTP API, no cloud | Yes |
| [Hoymiles through OpenDTU (local API)](hoymiles-opendtu.md) | HM, HMS and HMT microinverters on an OpenDTU | Local HTTP API, no cloud | Yes (admin password) |
| [OpenDTU or AhoyDTU over MQTT](opendtu-ahoydtu-mqtt.md) | Hoymiles HM / HMS / HMT on an OpenDTU or AhoyDTU | Another integration's entities (MQTT) | OpenDTU: yes; AhoyDTU: no |
| [Hoymiles Wi-Fi inverters](hoymiles-wifi.md) | HMS-…W-…T with built-in Wi-Fi, DTU-WLite / DTU-Pro | Another integration's entities | No (its limit is persistent) |
| [APsystems EZ1 (APsystems integration)](apsystems-integration.md) | EZ1 models with the local API | Another integration's entities | Yes |
| [EcoFlow PowerStream](ecoflow-powerstream.md) | PowerStream 600 W / 800 W | Another integration's entities (EcoFlow cloud) | No |
| [Zendure SolarFlow with no battery pack](zendure-solarflow.md) | SolarFlow 800 / 800 Pro used without a pack | Local HTTP API, no cloud (or Zendure-HA's entities) | Yes (local API) |
| [Enphase IQ microinverters](enphase-envoy.md) | Any IQ system behind an Envoy / IQ Gateway | Another integration's entities | No |
| [Any other kit (Home Assistant entities)](home-assistant-entities.md) | Anything: a smart plug the kit plugs into works for every make | Another integration's entities | Yes, if it shows a number entity |

The pages marked *another integration's entities* are found by themselves: **Look for plug-in solar** on the Inverters tab offers each
inverter that integration has set up, ready to add, with its output limit where there is a safe one.

Batteries with a solar inverter built in (a Zendure SolarFlow with a battery pack, EcoFlow STREAM, Anker Solarbank, APsystems EZHI, Hoymiles MS-A2
and others) are batteries, not plug-in solar: see [the list of batteries](../batteries/README.md).

**Not yet verified on hardware:** the EZ1, OpenDTU and SolarFlow readers and every output limit are tested against simulators built from
the vendors' API documentation and source. Use **Test** in its form to check the reading first.

Every reading ends up in HomePower's common meter reading (`core/meters.MeterReading`); the code that fills it is named on each
page (`custom_components/homepower/meter_sources.py`, `drivers/`).
