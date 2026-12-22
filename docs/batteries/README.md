# Supported batteries: where each figure comes from

One page per battery HomePower supports (the catalogue in `custom_components/homepower/core/profiles.py`). Each page
says, for every item of data: where it is read from (register, API key or entity), how it is checked and scaled, what
HomePower works out from it, and where it is used (sensors, panel, planning, control, alerts).

| Battery | Vendor | Connection |
|---|---|---|
| [Anker SOLIX Solarbank Max AC](anker-solarbank-max-ac.md) | Anker | Local Modbus TCP |
| [Anker SOLIX Solarbank Max](anker-solarbank-max.md) | Anker | Local Modbus TCP |
| [Anker SOLIX XE AC](anker-xe-ac.md) | Anker | Local Modbus TCP |
| [Anker SOLIX XE](anker-xe.md) | Anker | Local Modbus TCP |
| [Anker SOLIX Solarbank 4 E5000 Pro](anker-e5000-pro.md) | Anker | Local Modbus TCP |
| [Anker SOLIX Power Dock (and the Solarbanks paired with it)](anker-power-dock.md) | Anker | Local Modbus TCP |
| [Anker SOLIX X1](anker-x1.md) | Anker | Local Modbus TCP |
| [EcoFlow STREAM AC](ecoflow-stream-ac.md) | EcoFlow | EcoFlow cloud (developer API) |
| [EcoFlow STREAM Pro](ecoflow-stream-pro.md) | EcoFlow | EcoFlow cloud (developer API) |
| [EcoFlow STREAM Ultra](ecoflow-stream-ultra.md) | EcoFlow | EcoFlow cloud (developer API) |
| [EcoFlow STREAM Ultra X](ecoflow-stream-ultra-x.md) | EcoFlow | EcoFlow cloud (developer API) |
| [EcoFlow STREAM Max](ecoflow-stream-max.md) | EcoFlow | EcoFlow cloud (developer API) |
| [EcoFlow STREAM AC 5000 / ES5000 (cloud)](ecoflow-stream-ac-5000-cloud.md) | EcoFlow | EcoFlow cloud (developer API) |
| [EcoFlow STREAM 5000 / AC 5000 (local Modbus)](ecoflow-stream-5000-local.md) | EcoFlow | Local Modbus TCP |
| [EcoFlow DELTA Pro 3 / DELTA 2 / DELTA 3 / RIVER / OCEAN Pro / Smart Home Panel](ecoflow-cloud.md) | EcoFlow | Another integration's entities (monitor only) |
| [APsystems EZHI](apsystems-ezhi.md) | APsystems | Local HTTP API |
| [Anker SOLIX Solarbank 2 / 3 (Anker Solix integration)](anker-solarbank-cloud.md) | Anker | Another integration's entities |
| [HomeWizard Plug-In Battery](homewizard-plugin-battery.md) | HomeWizard | Local HTTPS API v2 |
| [Tesla Powerwall 2 / 3](tesla-powerwall.md) | Tesla | Another integration's entities |
| [Indevolt SolidFlex / PowerFlex](indevolt.md) | Indevolt | Local HTTP API |
| [Zendure SolarFlow](zendure-solarflow.md) | Zendure | Local HTTP API |
| [Zendure Hub / Hyper / ACE / AIO](zendure-ha.md) | Zendure | Another integration's entities |
| [Marstek Venus E / A / D](marstek-venus.md) | Marstek | Local Modbus TCP |
| [Sessy](sessy.md) | Sessy | Local HTTP API |
| [Hoymiles MS-A2 / HiBattery](hoymiles.md) | Hoymiles | MQTT (Home Assistant's broker) |
| [Huawei SUN2000 with LUNA2000](huawei-luna2000.md) | Huawei | Local Modbus TCP |
| [FoxESS H1 / H3](foxess.md) | FoxESS | Local Modbus TCP |
| [Sungrow SH hybrid](sungrow-sh.md) | Sungrow | Local Modbus TCP |
| [SolaX hybrid](solax-hybrid.md) | SolaX | Local Modbus TCP |
| [GoodWe hybrid (GoodWe integration)](goodwe.md) | GoodWe | Another integration's entities |
| [Victron GX with ESS (control)](victron-gx-ess.md) | Victron | Local Modbus TCP |
| [Sigenergy SigenStor / Sigen hybrid](sigenergy.md) | Sigenergy | Local Modbus TCP |
| [SolarEdge StorEdge / Home Battery](solaredge-storedge.md) | SolarEdge | Local Modbus TCP |
| [AlphaESS SMILE](alphaess.md) | AlphaESS | Local Modbus TCP |
| [Solis hybrid / Zonneplan Nexus](solis-hybrid.md) | Solis | Local Modbus TCP |
| [Sunsynk / Deye hybrid](sunsynk-deye.md) | Sunsynk / Deye | Local Modbus TCP |
| [Victron GX system (read-only)](victron-gx.md) | Other | Local Modbus TCP |
| [Other battery via a Modbus register map](modbus-register-map.md) | Other | Local Modbus TCP |
| [Other battery (Home Assistant entities)](home-assistant-entities.md) | Other | Another integration's entities |

Every reading ends up in HomePower's common model (`core/models.Actual`); the code that fills it is the driver
named on each page (`custom_components/homepower/drivers/`, `adapters/`).
