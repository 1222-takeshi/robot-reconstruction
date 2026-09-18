# Visual review contact sheets

Generate a separate, ordered review sheet set for each prepared session. This
does not change frames or select them: red borders identify **review candidates**
derived from metric extrema only, not rejected frames.

```bash
uv run --with pillow==12.3.0 python scripts/generate_contact_sheets.py \
  --session datasets/prepared/main-front/photogrammetry-v1 \
  --metrics results/frame-quality/main-front-photogrammetry-v1-final/frame_metrics.csv \
  --output results/visual-review/main-front
```

Each JPEG tile shows the frame index, extraction timestamp, sharpness, and
similarity to the preceding frame. `review_index.json` records each page's
ordered frame/timestamp associations and review candidates. Outputs must be in
a new or empty directory outside the prepared session; they remain ignored.

Use 30 frames per sheet for `main-front` and 20 for `backside` (`--frames-per-sheet`).
Inspect candidates and viewpoint coverage visually; this tool makes no keep or
reject decision.

Create a manifest with every frame initially marked `review`, edit it only after
human inspection, then validate its frame/timestamp linkage:

```bash
uv run --with pillow==12.3.0 python -m scripts.frame_selection_manifest --session datasets/prepared/main-front/photogrammetry-v1 --template results/visual-review/main-front-selection.json
uv run --with pillow==12.3.0 python -m scripts.frame_selection_manifest --session datasets/prepared/main-front/photogrammetry-v1 --validate results/visual-review/main-front-selection.json
```

After a reviewed manifest is finalized, copy its validated JSON unchanged to
`configs/selections/<session>-v1.json`. Those tracked selection configs—not the
ignored review artifacts—are the canonical reconstruction input definitions.
