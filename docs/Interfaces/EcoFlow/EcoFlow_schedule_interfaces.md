# EcoFlow schedule interfaces: ES5000 (EnergyStorage3) and STREAM Ultra X

Worked out on 2026-12-16 from the EcoFlow app 6.18.3.5 (APKPure XAPK). Marked **Confirmed** (seen in the app's code),
**Live** (seen on the owner's devices) or **Untested**. Serial numbers, account ids and keys are written as placeholders.

## 1. How the app is built (Confirmed)

- Native Android (27 dex files, not packed or encrypted) plus **React Native device panels**: plain (minified) JavaScript
  bundles in `assets/bundle/<Panel>/<version>/<Panel>.bundle`, and a web asset pack (`H5OfflineAssetPack.apk`).
- Relevant panels:
  - `EnergyStorage3`: the ES5000 family ("es3"; schedule tasks are called "bkw" timer tasks). It carries the full
    protobuf schema as protobufjs JSON.
  - `Bay`: the STREAM panel (Ultra / Ultra X / AC Pro), with compiled protobufjs classes. It uses the **time task V2**
    scheme. `Space` and `AiMode` also use both schemes.
- The panels send commands through a native bridge (`appUpdatePB`, `handlerSendPropertyCommand`), which publishes them on
  the private app MQTT: `/app/<userId>/<sn>/thing/property/set` (and `get`, replies on `.../set_reply` / `get_reply`).
  Device reports arrive as protobuf on the same private feed. Private HTTP paths seen in the dex files:
  `/app/user/device/quota`, `/iot-service/device/task/list`, `/iot-service/tou/strategy/data`,
  `/tou-service/tou/strategy/data`.
- Command header for both families: `src` 33 (app), `dst` 2, `cmdSet` (= `cmdFunc`) **254**, `protocolVer` V4.

## 2. ES5000 (EnergyStorage3 family): "bkw" timer tasks (Confirmed from code)

### 2.1 Where the schedule lives

- **Read:** the device's regular property report `DisplayPropertyUpload` (`cmdId` 39) carries
  `bkwTimerTaskListReport` = **field 40**, `{bkwTimerTaskConfig: [BkwTimerTaskConfig, ...]}`. The app has no separate
  "get schedule" request: it takes the list from the latest report in its device store
  (`deviceData.bkwTimerTaskListReport.bkwTimerTaskConfig`). To make the device send a full report, the protocol has
  the action `activeDisplayPropertyFullUpload` (`ActionCmd` field 23, `cmdId` 37) and `getDeviceOtherProperty`
  (`ActionCmd` field 5, action id 19).
- **Write:** `PropertyCmd` (`cmdId` 38) with `actionId` **39** (`BKW_TIMER_TASK_LIST_REPORT_SET`) and
  `bkwTimerTaskListReport` (PropertyCmd field 39) holding the rows to add, update or delete.
- **Mode:** `workMode` (PropertyCmd field 25, `WORK_MODE_SET` 25): `SELF_CONSUMPTION` 0, `AI_MODE` 1, **`TIMER_TASK` 2**,
  `POU_MODE` 3, `EMERGENCY_STOP` 4. **Live:** the ES5000 reports `workMode = "TIMER_TASK"` (HomePower raw reading).
- HomePower already writes `workMode` and `bpBackupConfig` to this device with the developer API's `cmdId` 38
  (`drivers/ecoflow.py`), so the developer API maps JSON onto this same protobuf scheme.

### 2.2 `BkwTimerTaskConfig`

| Field | # | Type | Meaning |
|---|---|---|---|
| `isCfg` | 1 | uint32 | 0 invalid, 1 add, 2 update, 3 delete (`BKW_TIMER_TASK_IS_CFG`) |
| `index` | 2 | uint32 | slot 1..max (the app's task id is `es3-bkw-<index>`) |
| `isEnable` | 3 | bool | task switched on |
| `isEffect` | 4 | bool | firmware says the task is in effect (a one-off task in the past is not) |
| `timeMode` | 5 | uint32 | 0 invalid, 1 daily, 2 weekly, 3 monthly, 4 once |
| `timeParam` | 6 | uint32 | weekly: day bitmask, bit 0 = Monday ... bit 6 = Sunday (127 = every day). Once: packed date `day \| month<<5 \| year<<9` |
| `timeTable` | 7 | repeated uint32 | first entry = `(end_minutes << 16) + start_minutes`; end 65535 = no end |
| `chgTask` | 8 | ChgTask | a charge task: `chgSource` 1, `chgMode` 2, `devTargetSoc` 3 (repeated `DeviceTargetSoc`) |
| `disChgTask` | 9 | DisChgTask | a discharge task: `homeNeedPower` 1 (W), `dischgMode` 2 |

A task is a charge task if `chgTask` is set, a discharge task if `disChgTask` is set. The app limits slots
(`SCHEDULE_TASK_MAX_EFFECTIVE_TASK_COUNT`) and groups (`SCHEDULE_TASK_MAX_GROUP_COUNT` = 10).

Other related messages in the same schema: `CfgTimeScheduleTask` (`timeScheduleTaskItemList` of
`{startTimestamp, endTimestamp, gridChgWh, gridDischgWh, chgWh, dischgWh, v2hOutputWh}`, target standalone/system: the
AI-mode plan), `AIScheduleData` (field 33), `BpSocConfig` (29), `BpBackupConfig` (30), `PeakShavingTaskCfg` (45).

## 3. STREAM (Ultra X): time task V2 (Confirmed from code)

- **Read the list:** `ConfigRead` (`cmdSet` 254, **`cmdId` 19**) with `actionId: [129]`. The device answers with
  `ConfigReadAck` (**`cmdId` 20**) whose field 129 is `readTimeTaskV2List` = `TimeTaskV2List {timeTask: [TimeTaskV2Item]}`.
  (`ConfigRead` is just `repeated uint32 actionId = 1`: the field numbers you want back. Field 129 comes from the
  reply's encode tag 1034 = 129 << 3 | 2.)
- **Live report:** the regular report carries `currentTimeTaskV2Item` (the task running now), `timeTaskChangeCnt`
  (changes when the list changes: re-read when it moves) and `timeTaskConflictFlag`.
- **Write:** `ConfigWrite` (`cmdSet` 254, **`cmdId` 17**, the same command HomePower uses for this battery's
  `cfgBackupReverseSoc` / `cfgEnergyStrategyOperateMode`) with `cfgTimeTaskV2Item`, one task per write.
- **Mode:** `energyStrategyOperateMode` (`operateSelfPoweredOpen`, `operateIntelligentScheduleModeOpen`, TOU, ...).
  **Live:** the Ultra X reports `operateSelfPoweredOpen` false and `operateIntelligentScheduleModeOpen` false.

### 3.1 `TimeTaskV2Item`

| Field | # | Type | Meaning |
|---|---|---|---|
| `rowNo` | 1 | uint32 | row in the list |
| `taskIndex` | 2 | uint32 | task id |
| `isCfg` | 3 | bool | row configured |
| `isEnable` | 4 | bool | switched on |
| `conflictFlag` | 5 | uint32 | clashes with another task |
| `timeMode` | 6 | TIME_TASK_MODE | 0 reserved, 1 per week, 2 once |
| `timeParam` | 7 | uint32 | day bitmask or date, as above (Inferred) |
| `timeTable` | 8 | uint32 | `(end_minutes << 16) + start_minutes` (Inferred: same helper) |
| `taskType` | 9 | TIME_TASK_TYPE | 0 AC charge, 1 AC discharge, 2 AC2 discharge, 3 DC charge, 4 DC2 charge, 5 DC discharge, 6/7 generator on/off, 8/9 USB charge/discharge, 10 AC bypass, 11 AC discharge only, 12 sharing SOC |
| `taskParam` | 10 | uint32 | the task's main value (power or SOC) |
| `taskParamDetail` | 11 | repeated `{type: 1, val: 2}` | extra parameters |

## 4. Getting the current schedules into HomePower

HomePower uses EcoFlow's **developer API** (`/iot-open/sign/...`, access/secret key), not the app's private API.

- **Live, 2026-12-16:** HomePower's normal `quota/all` reply holds **no schedule**: 11 keys for the ES5000
  (`workMode` among them) and 96 for the Ultra X (no time-task keys). HomePower's `normalise()` would flatten a
  `bkwTimerTaskListReport` into a `bkwTimerTaskConfig` list if it ever arrived.
- **To test (probe `ecoflow_schedule_probe.py`):**
  - A, read-only: does a by-name quota request (`POST /iot-open/sign/device/quota`, `quotas: [bkwTimerTaskListReport, ...]`)
    return them?
  - B, asks the battery to report (no setting changes): ES5000 `cmdId` 37 `{activeDisplayPropertyFullUpload: true}`;
    Ultra X `cmdId` 19 `{actionId: [129]}`. Then watch the developer MQTT feed (`/open/<account>/<sn>/quota`,
    `set_reply`, `get_reply`) and `quota/all`.
- **Result (Live, 2026-12-16, a working developer key):** it does not carry them.
  - The by-name request returned only `workMode` ("TIMER_TASK") for the ES5000 and nothing for the Ultra X.
  - Both report requests were accepted (code 0), but the developer MQTT feed only relayed power and battery readings.
    `quota/all` afterwards still had no schedule keys (Ultra X: only the two `energyStrategyOperateMode` flags).
- **Decision (owner, 2026-12-16):** HomePower reads and writes schedules through the app login (email + password),
  section 5. That works for any EcoFlow owner. Developer keys are per account and showed only the owner's own devices.
- The app login is EcoFlow's private API (EcoFlow account login, protobuf on
  `/app/<userId>/<sn>/thing/property/get|set`), which the app itself uses.

## 5. The app's own API (email + password): Live, 2026-12-16

The owner has an EcoFlow app login, not developer keys, so this is the route that was tested.

- **Login:** `POST https://api.ecoflow.com/auth/login`, JSON `{email, password: base64(password), scene: "IOT_APP",
  userType: "ECOFLOW"}`, headers `lang: en_US`. Reply `data.token`, `data.user.userId`. Then
  `Authorization: Bearer <token>` on everything else.
- **Devices:** `GET /app/user/device/list` lists `sn`, `deviceName`, `productType`, `model`, `online` and firmware.
  - The ES5000 shows as "STREAM 5000" (productType 396, model 1).
  - The Ultra X is productType 56, model 5.
- **MQTT login:** `GET /iot-auth/app/certification?userId=<userId>` returns `certificateAccount`,
  `certificatePassword`, `url` and `port` (8883, TLS). The client id is `ANDROID_<UUID>_<userId>`.
- **Topics:**
  - Reports arrive on `/app/device/property/<sn>`.
  - Commands go to `/app/<userId>/<sn>/thing/property/set`; replies come back on `.../set_reply` and `get_reply`.
- **Envelope:** protobuf `HeaderMessage {repeated Header header = 1}`. The `Header` fields are:
  - `pdata` 1, `src` 2, `dest` 3, `d_src` 4, `d_dest` 5, `enc_type` 6, `check_type` 7;
  - `cmd_func` 8, `cmd_id` 9, `data_len` 10, `need_ack` 11, `is_ack` 12, `seq` 14;
  - `product_id` 15, `version` 16, `payload_ver` 17, `from` 23, `device_sn` 25.
  - When `enc_type` is 1, `pdata` is XORed with the low byte of `seq`.
  - The devices send `src` 2 → `dest` 32 (app). Reports seen:
    - ES5000: `254/39` (display report), `254/40` (runtime report), `32/50`, `32/2`.
    - Ultra X: `254/21` (display report, incremental), `254/22` (runtime report), `32/50`, `32/2`.
- **Server-side HTTP does not hold the schedule:**
  - `/iot-service/device/task/list` and `/iot-service/app/device/property/initData` return empty.
  - `/iot-service/device/property` returns only the location and time zone.
  - `/app/user/device/quota` and `/app/device/property/listDeviceProperty` answer 405 to a GET; they are probably POST.

### 5.1 ES5000: the schedule arrives in its normal report (Live)

Listening only, with nothing sent, the ES5000's `254/39` report carried field 40 (`bkwTimerTaskListReport`) within
90 s. Decoded on 2026-12-16 at about 15:14 (all rows `isCfg` 2, `isEnable` 1, `timeMode` 1 = daily, `timeParam` 0):

| index | window | task | effect now |
|---|---|---|---|
| 4 | 00:00–01:00 | charge to 100 %, grid charge limit 1000 W | 0 |
| 1 | 01:00–07:30 | charge to 100 %, grid charge limit 1000 W | 0 |
| 2 | 07:30–16:00 | discharge (`homeNeedPower` 0) | 1 |
| 6 | 16:00–23:30 | discharge (`homeNeedPower` 0) | 0 |
| 3 | 23:30–24:00 | charge to 100 % (no limit field) | 0 |

- `timeTable` is a packed repeated uint32: `(end << 16) | start` in minutes from midnight. An end of 0 means midnight.
- `DeviceTargetSoc` = `{sn 1, targetSoc 2, chgFromGridPowerLimited 3 (W)}`.
- `isEffect` = 1 marks the row running now.
- Index 5 is unused: indexes need not be continuous.

### 5.2 Ultra X

- Its regular `254/21` report carries only power readings, and the `254/22` report carries no time-task fields.
- The list has to be asked for: `cmd_func` 254, `cmd_id` 19, `pdata` = `ConfigRead {actionId: [129]}` = hex
  `0a028101`. The answer should be `cmd_id` 20 field 129.
- **Confirmed:** the app's `useScheduleList` (Bay) does exactly this, through `sendCommandReadWrite({actionId: [129]})`.
  It retries after 3 s, times out after 10 s and waits for `cmd_id` 20. Writes are `cfgTimeTaskV2Item` via cmd 17,
  then a re-read 500 ms later.
- **Live, 2026-12-16, about 15:22:**
  - `ConfigRead [129]` got an empty `cmd_id` 20 ack on `set_reply`.
  - `ConfigRead [6, 7, 129]` returned `cfgUtcTime` 6 and `cfgUtcTimezone` 7 = 0, but no field 129. So the read works,
    and the device returned no task list.
  - A full report (`ConfigWrite` cmd 17 field 71 `activeDisplayPropertyFullUpload` = true, pdata `b80401`) showed
    `energyStrategyOperateMode` (393) = `{operateScheduledOpen: true}`, with no `currentTimeTaskV2Item` (126) and no
    `timeTaskChangeCnt` (286).
  - In short: Scheduled mode is on, and the device reports no tasks.
- `EnergyStrategyOperateMode`: `operateSelfPoweredOpen` 1, `operateScheduledOpen` 2, `operateTouModeOpen` 3,
  `operateIntelligentScheduleModeOpen` 4. The developer API shows only fields 1 and 4, which is why HomePower never saw
  the Scheduled flag.
- In the Bay schema, `DisplayPropertyUpload` holds `currentTimeTaskV2Item` 126, `cfgTimeTaskV2Item` 127 (write),
  `timeTaskConflictFlag` 285, `timeTaskChangeCnt` 286 and `energyStrategyOperateMode` 393.

### 5.3 Ultra X: the real schedule is field 584 of the full report (Live, 2026-12-16)

- The time-task V2 list (`ConfigRead [129]`) is empty on this Ultra X (firmware 3.1.0.81 / 1.0.2.22). The schedule the
  app shows is in **field 584** of the `254/21` display report.
- That field arrives in the full report. To get one, send `ConfigWrite` (cmd 17) with field 71
  `activeDisplayPropertyFullUpload` = true, pdata `b80401`, which changes no setting. It is not in the small
  incremental reports.
- No schema for 584 exists in the 6.18.3.5 panels, so the layout below is decoded from live data. It is the ES5000's
  `BkwTimerTaskConfig` with renumbered fields. The owner's description ("charges from midnight and ends by 7:30am")
  matches index 1.
- The layout: `584 = {1: [row, ...]}`. Each row is:

| # | meaning (Inferred) |
|---|---|
| 2 | isCfg (2) |
| 3 | index |
| 4 | isEnable (absent = off) |
| 5 | isEffect (1 = running now) |
| 8 | timeMode (1 = daily) |
| 9 | timeParam |
| 10 | timeTable, packed `(end << 16) \| start` minutes |
| 11 | chgTask `{1: chgSource, 3: {1: sn, 2: targetSoc, 3: grid charge limit W}}` |
| 12 | disChgTask (empty = `homeNeedPower` 0) |

Decoded at about 15:23:

| index | on | window | task |
|---|---|---|---|
| 1 | yes | 00:00–07:30 | charge to 100 %, limit 1000 W |
| 3 | yes (running) | 07:30–16:00 | discharge |
| 2 | yes | 16:00–23:30 | discharge |
| 4 | **off** | 18:00–21:30 | charge to 100 %, limit 1200 W |

- Field 976 in the same report is `timezoneChangeList` (daylight-saving change times), not a schedule.
- **Writing:** see 5.4.

### 5.4 Writes captured from the app (Live, 2026-12-16 15:25–15:30)

The capture subscribed to `/app/<userId>/<sn>/thing/property/set`, which the app's own commands arrive on, while the
owner edited tasks in the app. Header from the app: `src` 32, `dest` 2, `d_src` 1, `d_dest` 1, `cmd_func` 254,
`need_ack` 1, `version` 3.

**When the app opens a battery's panel:**
- It publishes an empty message to `.../thing/property/get`. The battery answers on `get_reply` with its complete
  reports, including the schedule.
- ES5000: it repeats `254/37` ActionCmd `{actionId 19, getDeviceOtherProperty(5) true}` (pdata `08132801`) and writes
  the clock (`254/38`, actionId 23).
- Ultra X: it repeats `254/17` `{cfgUtcTime(6): <unix s>, activeDisplayPropertyFullUpload(71): true}`.

**ES5000 write = the whole list.** `PropertyCmd` `254/38`: `{actionId(1): 39, bkwTimerTaskListReport(39):
{bkwTimerTaskConfig(1): [every row]}}`.
- Every row is sent, with `isCfg` 2 (update) and the same fields as the report.
- `chgTask` = `{chgSource 1: 1, chgMode 2: 0, devTargetSoc 3: {sn, targetSoc 100, chgFromGridPowerLimited W}}`.
  A limit of 0 is sent as 0.
- The battery's next `254/39` report shows the new list within about 2 s.
- Seen: slot 1's limit 1000 → 900 W, then back to 1000 W. The report confirmed both.

**Ultra X write = one task.** `ConfigWrite` `254/17`: `{cfgUtcTime(6): <unix s>, 595: {1: row}}`.
- The row uses the field numbers of report field 584:
  - 2 isCfg = 2
  - 3 index
  - 4 isEnable (left out to switch the task off)
  - 5 isEffect = 0
  - 8 timeMode = 1
  - 9 timeParam = 0
  - 10 timeTable (packed)
  - 11 chgTask `{1: 1, 3: {1: sn, 2: targetSoc, 3: limit W}}`
  - 12 = 0 (a uint32, sent on every write; meaning Unknown)
- The next full report (584) shows the change within about 2 s.
- Seen on task 1, in order:
  - limit 1000 → 900 W;
  - back to 1000 W, but with the window now 00:00–08:00;
  - switched off;
  - switched on.
- The battery accepted a window that overlaps task 3 (07:30–16:00).
- The owner then restored 00:00–07:30 and set 900 W (15:30:02). The report at 15:30:04 confirmed it.
- **Rule (owner): tasks must not overlap.** The battery does not enforce this, so HomePower must check every write
  against all the other enabled tasks before sending it.

Neither write needs the app's cloud: both are plain MQTT commands on the app channel, and the battery confirms them in
its own reports. Raw captures (which contain serials) are in the git-ignored `data/` folder.

### 5.5 Writes sent by our own code (Live, 2026-12-16 15:32–15:35)

These were built by `tools/make_test_writes.py` and sent by `tools/ecoflow_app_session.py` on the app channel, using
the formats in 5.4. Our header was `src` 32, `dest` 2, `d_src` 1, `d_dest` 1, `cmd_func` 254, `need_ack` 1,
`version` 3, `payload_ver` 1, `from` "Android", `device_sn`, with no `product_id`. The batteries accepted it.

| when | battery | change | battery's answer | restored |
|---|---|---|---|---|
| 15:32:15 | Ultra X | task 4 (off) limit 1200 → 1100 W | no direct ack; the full report at 15:33:05 showed 1100 W, task still off, others unchanged | 15:33:18 → report 15:33:30 shows 1200 W |
| 15:33:38 | ES5000 | slot 1 limit 1000 → 950 W (whole list re-sent) | `set_reply` `254/38` within 1 s: `{actionId 39, result(2): 1, list}`; the `254/39` report showed 950 W | 15:34:35 → report 15:34:37 shows 1000 W |

What HomePower needs to know:
- **ES5000:** the battery acknowledges on `set_reply` with result 1 and echoes the list it now holds. Treat that as
  the confirmation.
- **Ultra X:** a `ConfigWrite` gets no `set_reply`. Confirm by asking for a full report (field 71) and checking field
  584. The report can take up to about 50 s to arrive.
- Our own commands echo back on `/thing/property/set` when subscribed there. A reader must not mistake its own echo
  for the app's write (`make_test_writes.py` reads the app's writes from before the test for this reason).
- Before writing, check the new task against all other enabled tasks for overlap; the battery won't refuse it.
- Overlaps already set in the app: HomePower can warn of them on the Schedules tab (#638, optional, off by default;
  `core/ecoflow_app.clashes`).
- Both batteries ended as they were before the test (ES5000: slots 1/4 at 1000 W; Ultra X: task 1 at 900 W, which is
  the owner's own setting, and task 4 off at 1200 W).

## 6. Tools

- `tools/ecoflow_schedule_probe.py`: developer-API probe (needs developer keys; not used, the owner has none).
- `tools/ecoflow_app_probe.py`: app-login probe, read-only (HTTP reads + 90 s MQTT listen, decodes the envelope).
- `tools/ecoflow_app_session.py`: app-login session that keeps MQTT open and sends commands dropped into `<out>/cmd/*.json`.
- `tools/make_test_writes.py`: builds the 5.5 test writes from a capture (has a dry-run mode).
- `tools/verify.py`: prints both schedules, acks and sends from a session log, from a given time.
- `tools/hp_live_read.py`: read-only live check of HomePower's own client (`drivers/ecoflow_app_cloud.py`): logs in (the
  password typed at a hidden prompt), reads both schedules, prints them without serials or names.

## 7. In HomePower (#558)

Built on sections 5.1 to 5.5, the same way as the Anker app's schedules (#554):

| Piece | What it does |
|---|---|
| `core/ecoflow_app.py` | HA-free. Protobuf in and out; the envelope (`envelope()` out, `messages()` in, enc_type 1 XOR undone); `read_report()` takes field 40 of `254/39` (ES5000, family `bkw`, plus `workMode` 25) and field 584 of `254/21` (Ultra X, family `stream`, plus 393 {2}); `Task` reads a row by the family's field map; `change()` checks the times, level, limit and **overlap** (`clash()`, over the week, a task past midnight running into the next day) and builds the write: ES5000 the whole list `254/38 {1:39, 39:list}`, Ultra X one row `254/17 {6:time, 595:{1:row}}`; fields not understood are sent back as the battery gave them; `acked()` reads the ES5000's `set_reply`; `pack`/`unpack` keep the last read over a restart; `match()` pairs batteries by `connection.sn`. |
| `drivers/ecoflow_app_cloud.py` | The app login (`/auth/login`, base64 password), token kept and renewed once when refused, `/app/user/device/list`, `/iot-auth/app/certification`. One short aiomqtt connection per read or change (client id `ANDROID_<uuid>_<userId>`). A read asks the ES5000 with ActionCmd `254/37 {1:19, 5:1}` (pdata `08132801`, answered in under a second with field 40) and the Ultra X with `254/17 {71:1}` (pdata `b80401`), asked again every 20 s, waiting up to 45 s. A change first asks the battery for its tasks as they are now (the ES5000 is sent its whole list, so an old copy would undo changes made in the app), then waits up to 2 minutes: the ES5000's ack, or the Ultra X's full report showing it. |
| `manager_ecoflow_app.py` | The reader (start, every 30 min, Refresh; retries 2 then 5 min; a refused login not retried) and the mixin: `ecoflow_app_view()` (live view `ecoflow_app`), save/refresh/remove, `set_ecoflow_task()`. Stored in `ihd_conf["ecoflow_app"]`. |
| websocket | `homepower/ecoflow_app/save`, `refresh`, `remove`, `task {key, index, enabled, start, end, soc, limit_w}` (admin). |
| panel | Schedules tab: today's timeline, a card for each task with Edit, the login form and Refresh; Plan tab: the tasks on the 24-hour timeline (in place of HomePower's for a monitor-only battery). |

Found while building it: ActionCmd `254/37 {actionId 19, getDeviceOtherProperty: true}` makes the ES5000 send its whole
state including field 40 at once (Live, 2026-12-16 15:42), so the client need not wait for the periodic report.
