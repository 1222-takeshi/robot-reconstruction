#!/bin/bash
# M17-08: one full render-vs-photo comparison cycle, no human steps.
#
#   run_cycle.sh <package.rrcapture> <repo-root> [out-dir] [base|full]
#
# The model variant comes from the 4th argument, else $MODEL_VARIANT,
# else "base".  "base" is the plate, tires and axle; "full" adds the
# equipment from build_robot_top.py.  Use a separate out-dir per variant
# to keep both sets of results.
#
# Steps: select views (pose geometry) -> build the current model and
# render it from the selected ARKit poses (Blender) -> build the photo
# silhouettes from ARKit depth -> compare (IoU, per-part indicators,
# defect list).  Artefacts land in the out-dir (default
# ~/m17compare/cycle); nothing is written to the repository.
set -euo pipefail
PKG=$(readlink -f "$1")
REPO=$(readlink -f "$2")
OUT=${3:-$HOME/m17compare/cycle}
VARIANT=${4:-${MODEL_VARIANT:-base}}
case "$VARIANT" in
    base) TOP_ARGS=() ;;
    full) TOP_ARGS=(--top-script "$REPO/scripts/m17_model/build_robot_top.py") ;;
    *) echo "unknown model variant: $VARIANT (expected base or full)" >&2; exit 2 ;;
esac
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)
PY=${M17COMPARE_PY:-$HOME/m17compare/venv/bin/python}
BLENDER=${M17COMPARE_BLENDER:-$HOME/rr185-run/run-blender.sh}
CMP="$REPO/scripts/m17_compare"
cd "$REPO"

"$PY" "$CMP/list_frames.py" --package "$PKG" --repo-root "$REPO" \
    --select 3 --out "$OUT/selection.json"
"$BLENDER" --background --python-exit-code 1 \
    --python "$CMP/render_views.py" -- \
    --selection "$OUT/selection.json" \
    --base-script "$REPO/scripts/m17_model/build_robot_base.py" \
    --out-dir "$OUT" \
    --model-variant "$VARIANT" ${TOP_ARGS[@]+"${TOP_ARGS[@]}"}
for idx in $("$PY" -c 'import json, sys
print(" ".join(str(v["frame_index"]) for v in json.load(open(sys.argv[1]))["selected"]))' "$OUT/selection.json"); do
    "$PY" "$CMP/photo_mask.py" --package "$PKG" --frame "$idx" \
        --alignment "$REPO/docs/m16-01-results/result.json" \
        --bbox "$OUT/bbox.json" --out-dir "$OUT"
done
"$PY" "$CMP/compare.py" --dir "$OUT" --selection "$OUT/selection.json" \
    --model-variant "$VARIANT"
echo "CYCLE_DONE variant=$VARIANT out=$OUT"
