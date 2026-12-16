# EcoFlow interfaces

Notes on how the EcoFlow app (6.18.3.5) reads and writes battery schedules, for HomePower's ES5000 and STREAM Ultra X.

- `EcoFlow_schedule_interfaces.md`: the schedule formats, the commands that read and write them, and how HomePower
  could read them through the developer API.
- `tools/ecoflow_schedule_probe.py`: a probe against the developer API. Stage A is read-only; stage B (`--ask-report`)
  asks the batteries to report their schedules and changes no setting. Keys go into hidden prompts.
- `data/` (git-ignored): probe output.

Where the app was unpacked: the panels that matter are `assets/bundle/EnergyStorage3` (ES5000) and `assets/bundle/Bay`
(STREAM). Both are plain JavaScript with the protobuf schema inside.
