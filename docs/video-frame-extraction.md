# Video frame extraction

`extract_frames.py` treats each invocation as one independent capture
session. The output directory must be new or empty; an existing session is
never appended to. This prevents frames from separate source videos from
being silently mixed.

```bash
uv run python scripts/extract_frames.py \
  --input <video> \
  --output datasets/prepared/<capture-id>/<preparation-id> \
  --start <seconds> \
  --end <seconds> \
  --fps <fps>
```

The output contains `frames/` and `metadata.json`. Frame names contain both a
sequence number and the requested source timestamp, for example
`frame_000001_t000012_500000.jpg`. `--end` is exclusive. If omitted, it uses
the source duration.

The primary video stream is selected explicitly as `0:v:0`; audio, subtitle,
data, and container metadata are not copied. FFmpeg display rotation is
applied. HDR input is converted deterministically with:

```text
zscale transfer=linear npl=100
format=gbrpf32le
tonemap mobius param=0.3 desat=0
zscale BT.709/full-range
format yuvj420p
```

Frames are high-quality 8-bit JPEG (`-q:v 2`). The JSON records source video
properties, extraction parameters, conversion parameters, and per-frame
timestamp mappings. It intentionally excludes GPS, location, and private
QuickTime metadata.
