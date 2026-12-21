# M17 asset index

Builds a deterministic, machine-readable index over the existing M17 records plus the M18 documents in
`docs/m18-00-design/`, `docs/m18-01-b0-audit/`, and
`docs/m18-02-so101-identity/`.
It does not add values or make new judgements about the records.

```bash
python3 scripts/m17_index/generate_index.py
python3 scripts/m17_index/generate_index.py --root DIR --out FILE
```

By default, the generated file is `docs/m17-asset-index.json`. `--root DIR`
selects the repository root to index, and `--out FILE` writes JSON to the
given file instead of stdout.

The output has these sections:

- `schema` — index format identifier.
- `documents` — files from the indexed M17 document directories (plus the M18
  directories `docs/m18-00-design/`, `docs/m18-01-b0-audit/`, and
  `docs/m18-02-so101-identity/`), with paths,
  byte counts, SHA-256 hashes, and Markdown titles where available.
- `captures` — capture records from the input-pack README table.
- `dimensions` — existing dimension ledger contents.
- `model_scripts` — file records for M17 model scripts.
- `gate_records` — matching Markdown table rows from indexed document
  directories (see limitation below).
- `structured_gate_records` — existing structured gate values.

Output is deterministic: JSON keys are sorted and use a fixed indentation.
The index contains no timestamps or absolute paths.

Limitation: `gate_records` are verbatim Markdown table rows from top-level
`README.md` files in the indexed document directories when a row contains one
of the tokens `pass`, `PASS`, `FAIL`, `fail`, `✓`, or `✗`. These are rows that
mention those tokens, not a re-judgement of gates. Rows using other wording are
not included.

## Consistency check

`check_links.py` mechanically verifies that every relative Markdown
link under `docs/` resolves to an existing file or directory, and that
the `documents` entries of `docs/m17-asset-index.json` match the files
the generator collects (nothing missing, nothing extra). It exits 1 and
prints each problem when a check fails.

```bash
python3 scripts/m17_index/check_links.py
python3 scripts/m17_index/check_links.py --root DIR --index FILE
```
