# Applying the fit-check measurements

Desk procedure for folding the results from [session-guide.md](session-guide.md) into the models. All dimensions in mm. Scripts named without a path are in `scripts/m17_model/`.

## 1. Transcribe

Copy the returned table into a work note. Keep the raw readings alongside the converted values.

| Quantity | Conversion |
|---|---|
| Motor block bottom | `MOTOR_BOTTOM_MM` = h_floor - 33.6 |
| Caster bracket bottom | `CASTER_BRACKET_BOTTOM_MM` = h_bracket - 33.6 |
| X positions | model X = 128.15 - (distance from plate front edge) |
| Y positions | left of the centre line is positive, right is negative |
| Caster ball | `CASTER_BALL_R_MM` = diameter / 2 |
| Centre offsets (battery Y, motor X, caster Y) | left of the centre line is positive along Y; ahead of the axle line is positive along X. Offsets of 1 mm or less are within measurement error: treat as 0 and add no parameter |
| Caster installed height | Check value only: expected = 46.8 - measured `PLATE_THICKNESS_MM`. Record any larger difference in the work note; do not force the caster parameters to match it |

Promote `CASTER_BALL_R_MM` to [measured] only if the diameter was measured directly with calipers on the ball's equator. If only the exposed ball height and a photo were recorded, do not treat them as a diameter: the value keeps [estimated] and that subcheck stays on the verify list.

## 2. Edit parameters

| Item | File | Parameter(s) | Tag change |
|---|---|---|---|
| 1: screw pitch | `build_robot_base.py` | Add `FRONT_SCREW_PITCH_X_MM`, `FRONT_SCREW_PITCH_Y_MM` near the plate parameters, citing the session as the source | new, [measured] |
| 2: plate thickness | `build_robot_base.py` | `PLATE_THICKNESS_MM` | [provisional] -> [measured] |
| 3: battery box | `build_robot_top.py` | `BATTERY_BOX_X_MM`, `BATTERY_BOX_Y_MM`; add `BATTERY_BOX_CENTRE_X_MM` / `BATTERY_BOX_CENTRE_Y_MM` only for an offset over 1 mm | [estimated] -> [measured] |
| 4: board and connector | `build_robot_top.py` | `BOARD_X_MM`, `BOARD_Y_MM`, `BOARD_THICKNESS_MM`, `BOARD_COMPONENT_H_MM`, `BOARD_CENTRE_X_MM`, `BOARD_CENTRE_Y_MM`, `CONNECTOR_X_MM`, `CONNECTOR_Y_MM`, `CONNECTOR_CENTRE_X_MM`, `CONNECTOR_CENTRE_Y_MM` | [estimated] -> [measured] |
| 5: motors | `build_robot_top.py` | `MOTOR_X_MM`, `MOTOR_Y_MM`, `MOTOR_CENTRE_Y_MM`, `MOTOR_BOTTOM_MM`; add `MOTOR_CENTRE_X_MM` only for an offset over 1 mm; if the left and right centre distances differ by over 1 mm, split `MOTOR_CENTRE_Y_MM` into left/right parameters | [estimated] -> [measured] |
| 6: caster | `build_robot_top.py` | `CASTER_CENTRE_X_MM`, `CASTER_BRACKET_X_MM`, `CASTER_BRACKET_Y_MM`, `CASTER_BRACKET_BOTTOM_MM`, `CASTER_BALL_R_MM`; add `CASTER_CENTRE_Y_MM` only for an offset over 1 mm. Installed height and attachment have no parameters: record them in the session results doc | [estimated] -> [measured] |
| 7: end section width | `build_robot_base.py` | `PLATE_END_SECTION_WIDTH_MM`; if front and rear differ, split into `PLATE_FRONT_SECTION_WIDTH_MM` / `PLATE_REAR_SECTION_WIDTH_MM` and update the outline builder | [estimated] -> [measured] |
| 8: equipment heights | `build_robot_top.py` | `BATTERY_BOX_H_MM`, `STRAP_PROUD_MM`, `CONNECTOR_H_MM` (heights above the plate top; strap above the box top) | [estimated] -> [measured] |
| 9: foot seating and fixing | none | No parameter; record the inspection outcome and the fixing decision in the results doc | none |

Notes:

- Change tags only for quantities actually measured, one value at a time. Anything not measured keeps its current tag and stays on the verify list.
- Parameters created by the update itself (the screw-pitch pair and any centre parameters) have no prior value or citation: they are created directly as [measured] with the session citation (step 3).
- Item 2 moves the plate bottom plane from +10.2 to 13.2 - thickness. The motor tops and caster bracket top in `build_robot_top.py` derive from it and move automatically.
- Item 1: `build_mount_example.py` may gain foot holes only after the pitch parameters exist. That is a separate design change, reviewed on its own.
- Item 9: move the feet only if the fixing method chosen in the session cannot be carried out at the current patches — for example an obstruction sits inside the contact area that method needs (the bonding face, or the clamp's grip), or clamp access is blocked for a chosen clamping method. An obstruction outside the areas the chosen method uses is recorded in the results doc, not acted on; and if bonding was chosen and is feasible, impossible clamping is not a reason to move the feet. Moving the feet means changing `FOOT_CENTRE_X_MM` / `FOOT_CENTRE_Y_MM` [design] in `build_mount_example.py` and regenerating the mount. This is a design change, not a measurement update.
- `BATTERY_STRAP_X_MM`, `STRAP_EMBED_MM` and the board component footprint (`BOARD_COMPONENT_X0_MM`, `BOARD_COMPONENT_X1_MM`, `BOARD_COMPONENT_Y_MM`) are not measured in this session and keep [estimated]; if the measured board size changed, check directly that the component block's X/Y ranges about the centre still lie inside the measured slab ranges — the scripts' FIT output does not check this (it checks the unioned board against the plate).

## 3. Update provenance

Update the provenance comments and source citations in the scripts, per value and according to its actual previous provenance: replace the photo-estimate citation for [estimated] values, and the placeholder note for the [provisional] plate thickness, with the session date and "physical session". Parameters created by the update (the screw-pitch pair, any centre parameters) have no prior citation to replace: create them with the session citation and the [measured] tag.

## 4. Regenerate

On DGX, using the Blender wrapper `~/rr185-run/run-blender.sh`, regenerate in order:

1. Base model
2. Top model
3. Mount

Confirm that the scripts' FIT checks pass with the new values, in particular:

- Mount clearances against the measured equipment (previously, against the estimates — as corrected 2026-12-10 under Issue #210: BatteryBox 18.0, ControlBoard 0.0 and ConnectorBlock 0.0 in plan view, both parts passing under the mount frame with 39.9 / 36.0 mm of vertical clearance. The values originally written here, 83.5 / 87.0, were computed against the flipped rear placement; see docs/m17-11-results/README.md).
- Motor/tire clearance (2.3 in the current model).

## 5. Re-run the gates

1. Run the repo scorer on the base script (`scripts/m17_scorer/score_run.py`). The full gate must PASS. The scorer's dimension checks cover the [measured] base dimensions.
2. Run the render comparison cycle (`scripts/m17_compare/run_cycle.sh`) and record the IoU change against the previous cycle.

## 6. Update documentation

- In `docs/m17-05-results/README.md`, update the verify list per subcheck, not per item: remove only the subchecks the returned evidence actually settles, and keep the rest with a note (for example the caster ball, if its diameter could not be measured directly). For item 9, replace the open wording with the recorded inspection outcome and fixing decision, and keep any unresolved point (such as screwed fixing awaiting holes) listed.
- Create `docs/m17-fitcheck/session-results.md` with the measured table, the fit outcome and the conclusions from the photos.

## 7. Pull requests

Use one PR per logical step if the diff grows:

- (a) Measurement transcription and parameter/tag updates, with regeneration evidence.
- (b) Mount design changes (holes or foot move), as a separate PR, only if item 1 or 9 forces them.

Each PR has an English title and a Japanese body with the test method, gets an independent review, and is squash merged after re-verifying the diff and head.

Binaries stay out of git. Record artefact hashes in the results doc as before.
