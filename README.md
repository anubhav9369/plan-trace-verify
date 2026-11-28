# plan-trace-verify

Verify an approval record exported by `plan-trace-export` — part of
the trustworthy agentic AI prototype for BRJP26100123 (Week 4:
multimodal tracing, after `plan-multimodal-trace` and
`plan-trace-export`).

## Why

A record that passed at export time can fail later: a file edited, a
file deleted, a trace rewritten. The approver who signed off and the
auditor who reads the record a month later need to know whether the
evidence still says what it said. This tool re-hashes every evidence
file listed in the manifest, checks the trace file itself against the
hash recorded at export time, and re-proves per-step coverage from the
trace — counting only modalities whose evidence is still intact.

## Use

```bash
python3 plan_trace_verify.py manifest.json trace.jsonl --plan plan.json \
    --base-dir examples --md verification.md --json verification.json
```

Exit codes: `0` = VERIFIED, every hash matches and every step is
proven; `1` = GAPS, nothing tampered but something is missing, unsafe
or unproven; `2` = TAMPERED, an evidence hash or the trace hash no
longer matches; `3` = INVALID input (bad JSON, missing file, wrong
manifest format).

## Rules (manifest v1.0.0, as written by plan-trace-export)

- The manifest must come from `plan-trace-export`, rules v1.0.0;
  anything else is INVALID, not a verdict.
- The trace file's SHA-256 must match the hash recorded in the
  manifest, or the trace itself changed since export — TAMPERED.
- Each evidence entry is re-hashed: matching is OK, a different hash
  is MODIFIED, a file that is gone is MISSING, and a reference that
  escapes `--base-dir` (an absolute path or `..`) is UNSAFE — it is
  never read and never counts as proof.
- A step is proven only by modalities whose evidence is still OK:
  every step needs at least one verified modality, and an
  irreversible step needs two.
- A trace event pointing at a file the manifest never listed is
  UNLISTED: no recorded hash exists to vouch for it, so the step it
  belongs to cannot be fully proven from this record.
- A MODIFIED file or a changed trace means TAMPERED even when every
  step still looks covered; a missing file is a gap, not tampering.

## Outputs

- **Markdown report** (`--md`): verdict, trace-hash check, one row
  per evidence file with recorded vs actual hash, per-step coverage,
  and any unlisted references.
- **JSON report** (`--json`): the same verdict, counts and per-item
  detail, machine-readable.

## Examples

`examples/` holds the same plan, trace and evidence as
`plan-trace-export`, plus three manifests and the verification report
each one produces:

- `manifest.json` → `verification-good.md` (VERIFIED, exit 0)
- `manifest-tampered.json` (one recorded hash altered) →
  `verification-tampered.md` (TAMPERED, exit 2)
- `manifest-missing.json` (one entry points at a deleted file) →
  `verification-missing.md` (GAPS, exit 1)

## Tests

```bash
python3 -m unittest discover -s tests -v
```

11 tests, stdlib only.
