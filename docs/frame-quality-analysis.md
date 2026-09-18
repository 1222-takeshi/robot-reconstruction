# Frame quality analysis

`analyze_frame_quality.py` writes diagnostic metrics for one prepared frame
session. It does not filter, rename, move, or modify images. The input
`metadata.json` supplies frame order and source timestamps; invalid or missing
metadata stops the analysis.

```bash
uv run --with pillow==12.3.0 python scripts/analyze_frame_quality.py \
  --session datasets/prepared/main-front/photogrammetry-v1 \
  --output results/frame-quality/main-front-photogrammetry-v1
```

The output directory must be new or empty and outside the input session. It
contains `frame_metrics.csv` and `summary.json`; generated results remain
ignored under `results/`.

CSV fields retain the session directory name, preparation ID, source filename,
frame path, and extraction timestamp. The diagnostic metrics are Laplacian
variance (after deterministic maximum-512-pixel resizing), mean grayscale
brightness, grayscale standard deviation, and normalized dHash similarity to
the immediately preceding extracted frame. They are not acceptance or rejection
thresholds and require visual review before any later frame-selection decision.
