# M17-14 Unlinked measurement checklist entries — inventory (Issue #240)

## What was run

The measurement checklist was regenerated from the current model scripts
and linked against the fit-check step definitions, then every unlinked
entry was classified. This is a documentation-only record: no model,
checklist, step definition, or script was changed, and no checklist
entries were added.

```bash
python3 scripts/m17_checklist/generate_checklist.py --format json --out /tmp/checklist.json
python3 scripts/m17_fitcheck/checklist_link.py /tmp/checklist.json --steps
```

Reproduced totals (identical to the report recorded after the checklist
link was added): **total 71, linked 28, unlinked 43**.

## Method

- Entry names, source files, and values are taken from the generated
  `m17-checklist/1` JSON. All 43 unlinked entries have provenance
  `estimated`: the values below are the **current model-script values**,
  not real measurements.
- Linking rule (`scripts/m17_fitcheck/checklist_link.py`): an entry is
  linked when a step in `scripts/m17_fitcheck/fitcheck_steps.py` records a
  parameter whose name, with any trailing `[...]` suffix removed, equals
  the entry name.
- Each unlinked entry is assigned to exactly one category by its source
  file and the geometry it describes. Entries that exist in both
  `build_robot_base.py` and `build_robot_base_v2.py` appear once per
  source file, so they are listed twice (once per file).

## Results

| Category | Source files | Unique names | Entries |
| --- | --- | ---: | ---: |
| 1. v2-variant-only | `build_robot_base_v2.py` | 7 | 7 |
| 2. Wheel / hub / tire detail | `build_robot_base.py`, `build_robot_base_v2.py` | 10 | 20 |
| 3. Plate outline detail | `build_robot_base.py`, `build_robot_base_v2.py` | 5 | 10 |
| 4. Plate-top equipment detail | `build_robot_top.py` | 6 | 6 |
| **Total** | | **28** | **43** |


### 1. v2-variant-only entries (7)

Parameters that occur only in `build_robot_base_v2.py` (rear hole and
rear slot).

| Name | Source file | Model value (mm unless noted) |
| --- | --- | ---: |
| `REAR_HOLE_DIAMETER_MM` | `build_robot_base_v2.py` | 3.5 |
| `REAR_HOLE_FORWARD_MM` | `build_robot_base_v2.py` | 13.0 |
| `REAR_HOLE_Y_MM` | `build_robot_base_v2.py` | 42.0 |
| `REAR_SLOT_FORWARD_MM` | `build_robot_base_v2.py` | 26.0 |
| `REAR_SLOT_LENGTH_MM` | `build_robot_base_v2.py` | 18.0 |
| `REAR_SLOT_WIDTH_MM` | `build_robot_base_v2.py` | 4.5 |
| `REAR_SLOT_Y_MM` | `build_robot_base_v2.py` | 36.0 |

### 2. Wheel / hub / tire detail dimensions (20)

Axle, hub, spoke, and tire-shoulder geometry present in both base
scripts (10 names x 2 files).

| Name | Source file | Model value (mm unless noted) |
| --- | --- | ---: |
| `AXLE_DIAMETER_MM` | `build_robot_base.py` | 5.4 |
| `AXLE_DIAMETER_MM` | `build_robot_base_v2.py` | 5.4 |
| `AXLE_END_INSET_MM` | `build_robot_base.py` | 1.5 |
| `AXLE_END_INSET_MM` | `build_robot_base_v2.py` | 1.5 |
| `HUB_BOSS_DIAMETER_MM` | `build_robot_base.py` | 14.0 |
| `HUB_BOSS_DIAMETER_MM` | `build_robot_base_v2.py` | 14.0 |
| `HUB_INNER_RECESS_MM` | `build_robot_base.py` | 2.0 |
| `HUB_INNER_RECESS_MM` | `build_robot_base_v2.py` | 2.0 |
| `HUB_RIM_RADIAL_MM` | `build_robot_base.py` | 3.5 |
| `HUB_RIM_RADIAL_MM` | `build_robot_base_v2.py` | 3.5 |
| `HUB_SPOKE_COUNT` | `build_robot_base.py` | 5 |
| `HUB_SPOKE_COUNT` | `build_robot_base_v2.py` | 5 |
| `HUB_SPOKE_RECESS_MM` | `build_robot_base.py` | 1.0 |
| `HUB_SPOKE_RECESS_MM` | `build_robot_base_v2.py` | 1.0 |
| `HUB_SPOKE_THICKNESS_MM` | `build_robot_base.py` | 4.0 |
| `HUB_SPOKE_THICKNESS_MM` | `build_robot_base_v2.py` | 4.0 |
| `HUB_SPOKE_WIDTH_MM` | `build_robot_base.py` | 8.0 |
| `HUB_SPOKE_WIDTH_MM` | `build_robot_base_v2.py` | 8.0 |
| `TIRE_SHOULDER_CHAMFER_MM` | `build_robot_base.py` | 3.0 |
| `TIRE_SHOULDER_CHAMFER_MM` | `build_robot_base_v2.py` | 3.0 |

### 3. Plate outline detail dimensions (10)

Cutout clearance, front corner radius, and the rear crescent / rear
corner geometry present in both base scripts (5 names x 2 files).

| Name | Source file | Model value (mm unless noted) |
| --- | --- | ---: |
| `CUTOUT_X_CLEARANCE_MM` | `build_robot_base.py` | 4.0 |
| `CUTOUT_X_CLEARANCE_MM` | `build_robot_base_v2.py` | 4.0 |
| `FRONT_CORNER_RADIUS_MM` | `build_robot_base.py` | 14.0 |
| `FRONT_CORNER_RADIUS_MM` | `build_robot_base_v2.py` | 14.0 |
| `REAR_CRESCENT_DROP_MM` | `build_robot_base.py` | 3.0 |
| `REAR_CRESCENT_DROP_MM` | `build_robot_base_v2.py` | 3.0 |
| `REAR_END_CORNER_X_MM` | `build_robot_base.py` | 22.0 |
| `REAR_END_CORNER_X_MM` | `build_robot_base_v2.py` | 22.0 |
| `REAR_END_CORNER_Y_MM` | `build_robot_base.py` | 40.0 |
| `REAR_END_CORNER_Y_MM` | `build_robot_base_v2.py` | 40.0 |

### 4. Plate-top equipment detail dimensions (6)

Component-block extent and embed, and strap width and embed, from
`build_robot_top.py`.

| Name | Source file | Model value (mm unless noted) |
| --- | --- | ---: |
| `BATTERY_STRAP_X_MM` | `build_robot_top.py` | 10.0 |
| `BOARD_COMPONENT_EMBED_MM` | `build_robot_top.py` | 0.5 |
| `BOARD_COMPONENT_X0_MM` | `build_robot_top.py` | -20.0 |
| `BOARD_COMPONENT_X1_MM` | `build_robot_top.py` | 15.0 |
| `BOARD_COMPONENT_Y_MM` | `build_robot_top.py` | 15.0 |
| `STRAP_EMBED_MM` | `build_robot_top.py` | 1.0 |

## Recorded observations

1. **Duplication:** 15 unlinked names appear in both
   `build_robot_base.py` and `build_robot_base_v2.py` (30 entries). 7
   names appear only in `build_robot_base_v2.py` and 6 only in
   `build_robot_top.py`. The 43 entries therefore correspond to **28
   unique names** (15 + 7 + 6). The `REAR_CRESCENT_DROP_MM` notes differ
   between the two base files in wording only; the value is 3.0 in both.
2. **Partial coverage (checked against `fitcheck_steps.py`):**
   - `b2_board` records `BOARD_COMPONENT_H_MM` (component height), but no
     step records the component block's extent
     (`BOARD_COMPONENT_X0_MM`, `BOARD_COMPONENT_X1_MM`,
     `BOARD_COMPONENT_Y_MM`) or embed (`BOARD_COMPONENT_EMBED_MM`).
   - `b2_battery_h` records `STRAP_PROUD_MM` (strap height above the box
     top), but no step records the strap width (`BATTERY_STRAP_X_MM`) or
     strap embed (`STRAP_EMBED_MM`).
   - `b1_endwidth` records `PLATE_END_SECTION_WIDTH_MM[front]` and
     `[rear]`, but no step records the plate outline detail entries in
     category 3.
   - No step records any parameter of the axle, hub, spoke, or tire
     shoulder (category 2) or of the v2 rear hole and slot (category 1).
3. **Missing-link check:** every unlinked name was compared with every
   step parameter name after applying the bracket-suffix rule (the suffix
   from the first `[` onward is removed; the only suffixed step
   parameters are `PLATE_END_SECTION_WIDTH_MM[front|rear]` and
   `MOTOR_CENTRE_Y_MM[left|right]`, and none of the unlinked entry names
   carries a suffix). No name-mismatch cases were found: no unlinked
   entry shares a parameter stem with a step parameter under a different
   spelling. The unlinked entries fall outside the parameters that any
   current session step records, consistent with the scope of
   `docs/m17-fitcheck/session-guide.md`, whose measurement table covers
   the plate, battery box and strap height, board, connector, motor and
   caster items and does not list the parameters above.

## Re-running

The two commands under "What was run" reproduce the totals and the
unlinked list. Values listed above are model-script values with
provenance `estimated`.
