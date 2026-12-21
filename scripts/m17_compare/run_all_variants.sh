#!/bin/bash
# Run the M17 comparison cycle for both model variants (base and full)
# and print a side-by-side overall IoU summary.
#
#   run_all_variants.sh [--dry-run] <package.rrcapture> <repo-root> [out-dir]
#
# Each variant runs through run_cycle.sh into its own out-dir
# (<out-dir>/base and <out-dir>/full; default out-dir
# ~/m17compare/all-variants).  run_cycle.sh itself is unchanged.
#
# Before running, the free GPU memory is reported when nvidia-smi is
# available; a very low free amount is shown as a warning but never
# stops the run.  Without nvidia-smi a warning is printed and the run
# continues.  If a cycle fails, a hint is printed that the GPU may be
# occupied by another process: under GPU contention Blender has been
# known to segfault (R10), so check GPU occupancy before re-running.
#
# Surfaceless fallback: if a variant's cycle fails on the first
# (default EGL) attempt, that variant is retried exactly once with
# EGL_PLATFORM=surfaceless, a path that has completed successfully
# under GPU contention where the default EGL path segfaulted.  The
# summary shows, per variant, which path succeeded ("default" or
# "surfaceless" in the "egl" column).  If the retry also fails, the
# run stops with an error.
#
# With --dry-run nothing is executed and no package is needed: the
# commands that would run are printed and the script exits 0.
set -uo pipefail

DRY_RUN=0
ARGS=()
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        -h|--help)
            echo "usage: $0 [--dry-run] <package.rrcapture> <repo-root> [out-dir]" >&2
            exit 0 ;;
        *) ARGS+=("$arg") ;;
    esac
done
if [ "${#ARGS[@]}" -lt 2 ] || [ "${#ARGS[@]}" -gt 3 ]; then
    echo "usage: $0 [--dry-run] <package.rrcapture> <repo-root> [out-dir]" >&2
    exit 2
fi
PKG=${ARGS[0]}
REPO=${ARGS[1]}
OUT=${ARGS[2]:-$HOME/m17compare/all-variants}
CYCLE="$REPO/scripts/m17_compare/run_cycle.sh"
LOW_FREE_MIB=1024

if [ "$DRY_RUN" -eq 1 ]; then
    echo "DRY_RUN: no commands will be executed"
    echo "DRY_RUN: would check free GPU memory with: nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits"
    printf 'DRY_RUN: bash %q %q %q %q base\n' "$CYCLE" "$PKG" "$REPO" "$OUT/base"
    printf 'DRY_RUN: bash %q %q %q %q full\n' "$CYCLE" "$PKG" "$REPO" "$OUT/full"
    printf 'DRY_RUN: fallback on failure: EGL_PLATFORM=surfaceless bash %q %q %q %q base\n' "$CYCLE" "$PKG" "$REPO" "$OUT/base"
    printf 'DRY_RUN: fallback on failure: EGL_PLATFORM=surfaceless bash %q %q %q %q full\n' "$CYCLE" "$PKG" "$REPO" "$OUT/full"
    printf 'DRY_RUN: would summarise overall IoU from %q and %q\n' "$OUT/base/comparison.json" "$OUT/full/comparison.json"
    exit 0
fi

# Refuse to share one out-dir between concurrent invocations: their
# comparison.json files would overwrite each other and the summary
# could mix results from different runs.
LOCK_DIR="$OUT/.run_all_variants.lock"
if ! mkdir -p "$OUT" || ! mkdir "$LOCK_DIR" 2>/dev/null; then
    echo "ERROR: another run_all_variants.sh run appears to be using $OUT (lock: $LOCK_DIR). Wait for it to finish or use a different out-dir." >&2
    exit 1
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT

# GPU free-memory check (advisory only; never stops the run).
# Every device is reported and checked, not just the first one.
if command -v nvidia-smi >/dev/null 2>&1; then
    GPU_ROWS=$(nvidia-smi --query-gpu=index,memory.free --format=csv,noheader,nounits 2>/dev/null)
    GPU_RC=$?
    if [ "$GPU_RC" -eq 0 ] && [ -n "${GPU_ROWS:-}" ]; then
        while IFS=',' read -r GPU_IDX GPU_FREE; do
            GPU_IDX=$(echo "$GPU_IDX" | tr -dc '0-9')
            GPU_FREE=$(echo "$GPU_FREE" | tr -dc '0-9')
            [ -n "$GPU_FREE" ] || continue
            echo "GPU ${GPU_IDX:-?} free memory: ${GPU_FREE} MiB"
            if [ "$GPU_FREE" -lt "$LOW_FREE_MIB" ]; then
                echo "WARNING: free GPU memory on GPU ${GPU_IDX:-?} is very low (${GPU_FREE} MiB < ${LOW_FREE_MIB} MiB); another process may be occupying the GPU. Continuing anyway." >&2
            fi
        done <<EOF_GPU
$GPU_ROWS
EOF_GPU
    else
        echo "WARNING: nvidia-smi is present but free GPU memory could not be read; continuing." >&2
    fi
else
    echo "WARNING: nvidia-smi not found; skipping GPU free-memory check and continuing." >&2
fi


BASE_EGL=default
FULL_EGL=default
for VARIANT in base full; do
    echo "=== variant: $VARIANT -> $OUT/$VARIANT ==="
    if bash "$CYCLE" "$PKG" "$REPO" "$OUT/$VARIANT" "$VARIANT"; then
        if [ "$VARIANT" = "base" ]; then BASE_EGL=default; else FULL_EGL=default; fi
    elif EGL_PLATFORM=surfaceless bash "$CYCLE" "$PKG" "$REPO" "$OUT/$VARIANT" "$VARIANT"; then
        echo "NOTE: variant '$VARIANT' succeeded on the surfaceless fallback (EGL_PLATFORM=surfaceless) after the default EGL attempt failed."
        if [ "$VARIANT" = "base" ]; then BASE_EGL=surfaceless; else FULL_EGL=surfaceless; fi
    else
        echo "ERROR: run_cycle.sh failed for variant '$VARIANT', including the surfaceless fallback (EGL_PLATFORM=surfaceless)." >&2
        echo "Hint: this may be caused by GPU occupancy - under GPU contention Blender has been known to segfault (R10). Check 'nvidia-smi' for other processes using the GPU, free the GPU if needed, and re-run." >&2
        exit 1
    fi
done

# Summary: overall (mean over views) IoU per variant from comparison.json.
PY=${M17COMPARE_PY:-python3}
if ! command -v "$PY" >/dev/null 2>&1; then
    PY=python3
fi
"$PY" - "$OUT/base/comparison.json" "$OUT/full/comparison.json" "$BASE_EGL" "$FULL_EGL" <<'PYEOF'
import json
import sys

def overall(path):
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception as exc:
        return None, None, 0, str(exc)
    views = data.get("views") or []
    ious = [v["iou"] for v in views if v.get("iou") is not None]
    judged = [v["iou_judged"] for v in views if v.get("iou_judged") is not None]
    mean = (sum(ious) / len(ious)) if ious else None
    mean_j = (sum(judged) / len(judged)) if judged else None
    return mean, mean_j, len(views), None

failures = 0
print("=== Summary: overall IoU (mean over views) ===")
print(f"{'variant':<8} {'IoU':>8} {'IoU_judged':>12} {'views':>6} {'egl':>12}")
for label, path, egl in (("base", sys.argv[1], sys.argv[3]),
                         ("full", sys.argv[2], sys.argv[4])):
    mean, mean_j, n, err = overall(path)
    if err is not None:
        failures += 1
        print(f"{label:<8} {'n/a':>8} {'n/a':>12} {0:>6} {egl:>12}  (comparison.json unreadable: {err})")
    else:
        fmt = lambda v: f"{v:.4f}" if v is not None else "n/a"
        print(f"{label:<8} {fmt(mean):>8} {fmt(mean_j):>12} {n:>6} {egl:>12}")
sys.exit(1 if failures else 0)
PYEOF
SUMMARY_RC=$?
if [ "$SUMMARY_RC" -ne 0 ]; then
    echo "ERROR: could not read overall IoU from at least one comparison.json; see summary above." >&2
    exit "$SUMMARY_RC"
fi
echo "ALL_VARIANTS_DONE"
