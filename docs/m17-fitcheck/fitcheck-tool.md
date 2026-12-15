# Fit-check session tool

A script that walks through [session-guide.md](session-guide.md) in the guide's own order (Part A, B1-B3, C) and records the answers to one JSON file. On-screen prompts are in Japanese; the items, parameter names and reference values come from the guide and are not changed by the tool. Standard library only (Python 3.9+).

```bash
python3 scripts/m17_fitcheck/fitcheck.py                 # start or resume (file: m17_fitcheck_session.json)
python3 scripts/m17_fitcheck/fitcheck.py --check         # missing-data report only; exit 1 if anything is missing
python3 scripts/m17_fitcheck/fitcheck.py --retry-skipped # ask the skipped steps again
python3 scripts/m17_fitcheck/fitcheck.py --redo STEP_ID  # discard and re-ask one step
python3 -m unittest tests.test_m17_fitcheck              # tests (mock input, no hardware)
```

Behaviour:

- Input is a value in mm or y/n. Non-numeric, negative, zero-for-sizes and implausibly large (over 1000) values are rejected and re-asked. Full-width digits are accepted.
- `s` skips a step and requires a reason; `q`, Ctrl-C or end of input stops. Each completed step is saved at once, so re-running continues at the first unanswered step (a step interrupted half-way is asked again from its start).
- Conversions in the guide (X from the front edge, left/right sign, `h - 33.6`, ball diameter / 2, screw pitch `W - d`) are done by the tool; raw readings are stored next to the converted values.
- Motor block X offset: the front and rear faces are entered as signed distances from the axle line (+ ahead, - behind) and averaged, so a block straddling the axle line (the model's assumption) gives 0. For a block fully ahead or behind this equals the guide's averaged distance with its direction.
- Questions the guide marks "if clamping" accept `-` (not applicable) and are recorded as null; the clamp-position step first asks whether clamping is being considered. Choosing clamping as the fixing method is refused if that was answered no.
- The session file must be well-formed (schema, record status); otherwise the tool exits with code 2 and does not overwrite it. The folder must be writable before any question is asked.
- Model values are shown as reference only and never written as measurements. A caster ball recorded by exposed height only stays `estimated` and is listed as missing; the tool never promotes an estimate to measured.
- At the end it lists steps that are unanswered, skipped (with the reason) or still estimated.

The session file holds real measurements: keep it out of git (the default name is in `.gitignore`). Applying the values to the models stays the desk procedure in [apply-measurements.md](apply-measurements.md).
