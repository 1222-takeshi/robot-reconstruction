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

If only the exposed ball height was recorded, do not treat it as a diameter. Keep `CASTER_BALL_R_MM` as estimated unless the photo supports a reliable value.

## 2. Edit parameters

| Item | File | Parameter(s) | Tag change |
|---|---|---|---|
| 1: screw pitch | `build_robot_base.py` | Add `FRONT_SCREW_PITCH_X_MM`, `FRONT_SCREW_PITCH_Y_MM` near the plate parameters, citing the session as the source | new, [measured] |
| 2: plate thickness | `build_robot_base.py` | `PLATE_THICKNESS_MM` | [provisional] -> [measured] |
| 3: battery box | `build_robot_top.py` | `BATTERY_BOX_X_MM`, `BATTERY_BOX_Y_MM`; add a centre parameter only if the X offset is not ~0 | [estimated] -> [measured] |
| 4: board and connector | `build_robot_top.py` | `BOARD_X_MM`, `BOARD_Y_MM`, `BOARD_THICKNESS_MM`, `BOARD_COMPONENT_H_MM`, `BOARD_CENTRE_X_MM`, `BOARD_CENTRE_Y_MM`, `CONNECTOR_X_MM`, `CONNECTOR_Y_MM`, `CONNECTOR_CENTRE_X_MM`, `CONNECTOR_CENTRE_Y_MM` | [estimated] -> [measured] |
| 5: motors | `build_robot_top.py` | `MOTOR_X_MM`, `MOTOR_Y_MM`, `MOTOR_CENTRE_Y_MM`, `MOTOR_BOTTOM_MM` | [estimated] -> [measured] |
| 6: caster | `build_robot_top.py` | `CASTER_CENTRE_X_MM`, `CASTER_BRACKET_X_MM`, `CASTER_BRACKET_Y_MM`, `CASTER_BRACKET_BOTTOM_MM`, `CASTER_BALL_R_MM` | [estimated] -> [measured] |
| 7: end section width | `build_robot_base.py` | `PLATE_END_SECTION_WIDTH_MM`; if front and rear differ, split into `PLATE_FRONT_SECTION_WIDTH_MM` / `PLATE_REAR_SECTION_WIDTH_MM` and update the outline builder | [estimated] -> [measured] |
| 8: equipment heights | `build_robot_top.py` | `BATTERY_BOX_H_MM`, `CONNECTOR_H_MM` (heights above the plate top) | [estimated] -> [measured] |
| 9: foot seating and fixing | none | No parameter; record the inspection outcome in the results doc | none |

Notes:

- Change tags only for quantities actually measured. Anything not measured keeps its current tag and stays on the verify list.
- Item 2 moves the plate bottom plane from +10.2 to 13.2 - thickness. The motor tops and caster bracket top in `build_robot_top.py` derive from it and move automatically.
- Item 1: `build_mount_example.py` may gain foot holes only after the pitch parameters exist. That is a separate design change, reviewed on its own.
- Item 9: if the patches are obstructed or clamping is impossible, move the feet by changing `FOOT_CENTRE_X_MM` / `FOOT_CENTRE_Y_MM` [design] in `build_mount_example.py` and regenerate the mount. This is a design change, not a measurement update.

## 3. Update provenance

Update the provenance comments and source citations in the scripts. For every value that changed tag, replace the photo-estimate citation with the session date and "physical session".

## 4. Regenerate

On DGX, using the Blender wrapper `~/rr185-run/run-blender.sh`, regenerate in order:

1. Base model
2. Top model
3. Mount

Confirm that the scripts' FIT checks pass with the new values, in particular:

- Mount clearances against the measured battery box (previously 18.0 against the estimate).
- Motor/tire clearance (2.3 in the current model).

## 5. Re-run the gates

1. Run the repo scorer on the base script (`scripts/m17_scorer/score_run.py`). The full gate must PASS. The scorer's dimension checks cover the [measured] base dimensions.
2. Run the render comparison cycle (`scripts/m17_compare/run_cycle.sh`) and record the IoU change against the previous cycle.

## 6. Update documentation

- In `docs/m17-05-results/README.md`, remove the measured items from the verify list and keep the rest.
- Create `docs/m17-fitcheck/session-results.md` with the measured table, the fit outcome and the conclusions from the photos.

## 7. Pull requests

Use one PR per logical step if the diff grows:

- (a) Measurement transcription and parameter/tag updates, with regeneration evidence.
- (b) Mount design changes (holes or foot move), as a separate PR, only if item 1 or 9 forces them.

Each PR has an English title and a Japanese body with the test method, gets an independent review, and is squash merged after re-verifying the diff and head.

Binaries stay out of git. Record artefact hashes in the results doc as before.
