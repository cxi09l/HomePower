# Anker SOLIX Power Dock (and the Solarbanks paired with it)

Profile `anker_power_dock` · driver `anker_modbus` · connection: **local Modbus TCP** (no cloud) · read every 10 s.

The Power Dock is the gateway of an Anker Solarbank system. Over Modbus TCP it answers **as the whole system paired with it**,
so HomePower reads and controls that system as one battery. Through it, batteries that cannot be reached on their own take
part too: the Solarbank E1600, Solarbank 2 E1600 Pro / Plus / AC and Solarbank 3 E2700 Pro. A Solarbank 4, Max or Max AC in
the Dock's system is synced through it as well (Anker's integration, README "How do I add a Power Dock").

**Add the Dock only**, not the batteries in its system as well: they are already in the Dock's figures, and adding them too
counts them twice and gives two controllers to one system.

Setup: update the Dock to firmware **1.0.3.0 or later** and the Anker app to **3.27.0 or later** (both due at the end of
December 2026), open the Dock's **Home Setup** page in the Anker app, switch on **Modbus TCP** and note the IP address shown
there. HomePower's scan finds the Dock and picks this model from the product code in its serial (DLSF, DKL5, DM4F). The Dock
takes one controlling Modbus client: switch off any other tool that talks to it.

Not yet checked on real hardware by HomePower.

## Registers

Anker's own integration (ha-anker-solix-official v1.6.0, config/2d753aa1...yaml) maps the Dock at exactly the registers of the
Solarbank Max AC (its file differs only in a label: the set point's direction is named the inverter's charge / discharge). So
every reading, the identity, the control writes and the settings sheet are as on
[the Solarbank Max AC page](anker-solarbank-max-ac.md), with these differences of meaning:

| Reading | On a Power Dock |
|---|---|
| `soc`, `power_w`, `rated_kwh` | The whole system paired with the Dock: its combined charge, battery power and rated capacity. The capacity offered when it is added is the system's. |
| `avail_charge_w`, `avail_discharge_w` and the maximum charge / discharge power at setup | What the whole system can take or give now. |
| `own_kwh`, `totals` | The system's lifetime counters (10262–10265, and 10022–10034), read as on the Max AC. |
| `temp_c` (10156) | Whatever the Dock reports there: not confirmed to be a battery's temperature. |

## Control

As on the Max AC: HomePower saves the work mode (10064), writes 3 (third-party control) and sends a signed set point to
10071–10072 (− charge, + discharge, 0 hold); handing back writes the saved mode again. The Dock shares the set point out
between its batteries itself.

See also: [the list of batteries](README.md), [`docs/DESIGN.md`](../DESIGN.md).
