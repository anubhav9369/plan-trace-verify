#!/usr/bin/env python3
"""Verify an approval record exported by plan-trace-export.

Re-hashes every evidence file listed in a manifest, checks the trace
file itself against the hash recorded at export time, and re-proves
per-step coverage from the trace - counting only modalities whose
evidence is still intact. A record that passed at export time can
fail later: a file edited, a file deleted, a trace rewritten.

Usage:
  python3 plan_trace_verify.py manifest.json trace.jsonl [--plan plan.json]
      [--base-dir DIR] [--md report.md] [--json report.json]

Exit codes:
  0 = VERIFIED - every hash matches and every step is proven
  1 = GAPS - nothing tampered, but something is missing, unsafe or unproven
  2 = TAMPERED - an evidence hash or the trace hash no longer matches
  3 = usage error / INVALID input (bad JSON, missing file, wrong manifest)

Only the standard library is used. Evidence paths are resolved under
--base-dir; a reference that escapes it (absolute path or "..") is
UNSAFE, is never read, and never counts as proof.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

TOOL = "plan-trace-verify"
TOOL_VERSION = "1.0.0"
EXPECTED_TOOL = "plan-trace-export"
EXPECTED_RULES = "1.0.0"
MODALITIES = {"text", "image", "audio", "video"}

EXIT_VERIFIED = 0
EXIT_GAPS = 1
EXIT_TAMPERED = 2
EXIT_INVALID = 3


class InvalidInput(Exception):
    """The manifest, trace or plan cannot be used as given."""


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_join(base, ref):
    """Resolve ref under base; return None when it escapes base."""
    if not isinstance(ref, str) or not ref:
        return None
    candidate = (base / ref).resolve()
    try:
        candidate.relative_to(base.resolve())
    except ValueError:
        return None
    return candidate


def load_json(path, what):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise InvalidInput(f"{what} not found: {path}")
    except json.JSONDecodeError as e:
        raise InvalidInput(f"{what} is not valid JSON ({path}): {e}")
    except OSError as e:
        raise InvalidInput(f"cannot read {what} ({path}): {e}")


def validate_manifest(manifest):
    """A verifier only trusts manifests in the format it understands."""
    if not isinstance(manifest, dict):
        raise InvalidInput("manifest must be a JSON object")
    if manifest.get("tool") != EXPECTED_TOOL:
        raise InvalidInput(
            f"manifest tool is {manifest.get('tool')!r}, expected "
            f"{EXPECTED_TOOL!r} - this verifier only checks its records"
        )
    if manifest.get("rules_version") != EXPECTED_RULES:
        raise InvalidInput(
            f"manifest rules_version is {manifest.get('rules_version')!r}, "
            f"expected {EXPECTED_RULES!r}"
        )
    for key in ("evidence", "trace_sha256", "steps", "plan_id", "plan_goal"):
        if key not in manifest:
            raise InvalidInput(f"manifest is missing required key: {key}")
    if not isinstance(manifest["evidence"], list):
        raise InvalidInput("manifest evidence must be a list")
    if not isinstance(manifest["steps"], dict):
        raise InvalidInput("manifest steps must be an object")
    recorded = manifest["trace_sha256"]
    if not isinstance(recorded, str) or len(recorded) != 64:
        raise InvalidInput("manifest trace_sha256 must be a 64-hex SHA-256")
    for i, entry in enumerate(manifest["evidence"]):
        for key in ("modality", "ref", "sha256", "step_id"):
            if key not in entry:
                raise InvalidInput(f"evidence entry {i} is missing key: {key}")
        if entry["modality"] not in MODALITIES:
            raise InvalidInput(
                f"evidence entry {i} has unknown modality: {entry['modality']!r}"
            )


def load_trace(trace_path):
    """Read a JSONL trace; return the list of events."""
    try:
        lines = Path(trace_path).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        raise InvalidInput(f"trace not found: {trace_path}")
    except OSError as e:
        raise InvalidInput(f"cannot read trace ({trace_path}): {e}")
    events = []
    for n, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as e:
            raise InvalidInput(f"trace line {n} is not valid JSON: {e}")
        if not isinstance(event, dict):
            raise InvalidInput(f"trace line {n} is not a JSON object")
        for key in ("step_id", "ts", "modality", "ref"):
            if key not in event:
                raise InvalidInput(f"trace line {n} is missing key: {key}")
        if event["modality"] not in MODALITIES:
            raise InvalidInput(
                f"trace line {n} has unknown modality: {event['modality']!r}"
            )
        events.append(event)
    return events


def load_plan_steps(plan_path):
    """Return {step_id: irreversible} from a plan file, or None."""
    if plan_path is None:
        return None
    plan = load_json(plan_path, "plan")
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        raise InvalidInput("plan must be a JSON object with a steps list")
    steps = {}
    for step in plan["steps"]:
        if not isinstance(step, dict) or "id" not in step:
            raise InvalidInput("plan step is missing its id")
        steps[step["id"]] = not step.get("reversible", True)
    return steps


def verify(manifest_path, trace_path, plan_path=None, base_dir=None):
    """Check a manifest + trace against the evidence on disk."""
    manifest = load_json(manifest_path, "manifest")
    validate_manifest(manifest)
    events = load_trace(trace_path)
    plan_steps = load_plan_steps(plan_path)

    base = Path(base_dir) if base_dir else Path(manifest_path).parent
    trace_actual = sha256_file(trace_path)
    trace_match = trace_actual == manifest["trace_sha256"]

    # Re-hash every evidence entry the manifest lists.
    evidence = []
    ok_by_ref = {}
    for entry in manifest["evidence"]:
        ref = entry["ref"]
        path = safe_join(base, ref)
        if path is None:
            status, actual = "UNSAFE", None
        elif not path.is_file():
            status, actual = "MISSING", None
        else:
            actual = sha256_file(path)
            status = "OK" if actual == entry["sha256"] else "MODIFIED"
        evidence.append({
            "step_id": entry["step_id"],
            "modality": entry["modality"],
            "ref": ref,
            "recorded_sha256": entry["sha256"],
            "actual_sha256": actual,
            "status": status,
        })
        if status == "OK":
            ok_by_ref.setdefault(ref, set()).add(entry["modality"])

    # Re-prove per-step coverage from the trace, counting only
    # modalities whose evidence is still intact on disk.
    steps = {}
    step_ids = set(manifest["steps"]) | {e["step_id"] for e in events}
    if plan_steps is not None:
        step_ids |= set(plan_steps)
    for step_id in sorted(step_ids):
        irreversible = None
        if plan_steps is not None and step_id in plan_steps:
            irreversible = plan_steps[step_id]
        elif step_id in manifest["steps"]:
            irreversible = bool(manifest["steps"][step_id].get("irreversible"))
        seen = sorted({e["modality"] for e in events if e["step_id"] == step_id})
        verified = sorted({
            e["modality"] for e in events
            if e["step_id"] == step_id and e["ref"] in ok_by_ref
            and e["modality"] in ok_by_ref[e["ref"]]
        })
        needed = 2 if irreversible else 1
        gap = None
        if not verified:
            gap = "no verified modality"
        elif len(verified) < needed:
            gap = (
                f"irreversible step needs {needed} verified modalities, "
                f"has {len(verified)}"
            )
        steps[step_id] = {
            "modalities": seen,
            "verified_modalities": verified,
            "irreversible": bool(irreversible),
            "proven": gap is None,
            "gap": gap,
        }

    # Trace events whose ref the manifest never listed are unproven
    # by construction: no recorded hash exists to check them against.
    unlisted = sorted({
        e["ref"] for e in events
        if e["ref"] not in {x["ref"] for x in manifest["evidence"]}
    })

    counts = {
        "evidence_ok": sum(1 for x in evidence if x["status"] == "OK"),
        "evidence_modified": sum(1 for x in evidence if x["status"] == "MODIFIED"),
        "evidence_missing": sum(1 for x in evidence if x["status"] == "MISSING"),
        "evidence_unsafe": sum(1 for x in evidence if x["status"] == "UNSAFE"),
        "steps_proven": sum(1 for s in steps.values() if s["proven"]),
        "steps_total": len(steps),
    }

    if not trace_match or counts["evidence_modified"]:
        verdict = "TAMPERED"
    elif (counts["evidence_missing"] or counts["evidence_unsafe"]
          or unlisted or counts["steps_proven"] < counts["steps_total"]):
        verdict = "GAPS"
    else:
        verdict = "VERIFIED"

    return {
        "tool": TOOL,
        "tool_version": TOOL_VERSION,
        "plan_id": manifest["plan_id"],
        "plan_goal": manifest["plan_goal"],
        "exported_at": manifest.get("generated_at"),
        "export_verdict": manifest.get("verdict"),
        "trace": {
            "recorded_sha256": manifest["trace_sha256"],
            "actual_sha256": trace_actual,
            "match": trace_match,
        },
        "evidence": evidence,
        "steps": steps,
        "unlisted_refs": unlisted,
        "counts": counts,
        "verdict": verdict,
    }


def render_markdown(report):
    lines = [
        f"# Verification — {report['plan_id']}",
        "",
        f"Goal: {report['plan_goal']}",
        "",
        f"**Verdict: {report['verdict']}** "
        f"(export said {report['export_verdict']}, "
        f"{report['exported_at'] or 'date unknown'})",
        "",
        "## Trace file",
        "",
        f"- Recorded SHA-256: `{report['trace']['recorded_sha256'][:12]}…`",
        f"- Actual SHA-256: `{report['trace']['actual_sha256'][:12]}…`",
        f"- Match: {'yes' if report['trace']['match'] else 'NO — the trace changed since export'}",
        "",
        "## Evidence",
        "",
        "| Step | Modality | Reference | Status | Recorded | Actual |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for x in report["evidence"]:
        actual = (x["actual_sha256"] or "—")[:12]
        lines.append(
            f"| {x['step_id']} | {x['modality']} | `{x['ref']}` | "
            f"{x['status']} | `{x['recorded_sha256'][:12]}` | `{actual}` |"
        )
    lines += [
        "",
        "## Steps",
        "",
        "| Step | Irreversible | Seen | Verified | Proven |",
        "| --- | --- | --- | --- | --- |",
    ]
    for step_id, s in report["steps"].items():
        lines.append(
            f"| {step_id} | {'yes' if s['irreversible'] else 'no'} | "
            f"{', '.join(s['modalities']) or '—'} | "
            f"{', '.join(s['verified_modalities']) or '—'} | "
            f"{'yes' if s['proven'] else 'no — ' + (s['gap'] or '')} |"
        )
    if report["unlisted_refs"]:
        lines += [
            "",
            "## Unlisted references",
            "",
            "These trace events point at files the manifest never "
            "recorded, so nothing can vouch for them:",
            "",
        ] + [f"- `{ref}`" for ref in report["unlisted_refs"]]
    lines += [
        "",
        "## Counts",
        "",
        f"- Evidence OK: {report['counts']['evidence_ok']}, "
        f"MODIFIED: {report['counts']['evidence_modified']}, "
        f"MISSING: {report['counts']['evidence_missing']}, "
        f"UNSAFE: {report['counts']['evidence_unsafe']}",
        f"- Steps proven: {report['counts']['steps_proven']} "
        f"of {report['counts']['steps_total']}",
        "",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Verify an approval record exported by plan-trace-export."
    )
    parser.add_argument("manifest", help="manifest.json from plan-trace-export")
    parser.add_argument("trace", help="the trace.jsonl the manifest covers")
    parser.add_argument("--plan", help="plan.json, for step reversibility")
    parser.add_argument("--base-dir", help="directory holding the evidence files")
    parser.add_argument("--md", help="write a Markdown verification report")
    parser.add_argument("--json", help="write the verification report as JSON")
    args = parser.parse_args(argv)

    try:
        report = verify(args.manifest, args.trace, args.plan, args.base_dir)
    except InvalidInput as e:
        print(f"INVALID: {e}", file=sys.stderr)
        return EXIT_INVALID

    if args.md:
        Path(args.md).write_text(render_markdown(report), encoding="utf-8")
    if args.json:
        Path(args.json).write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )

    c = report["counts"]
    print(f"Verdict: {report['verdict']} — {report['plan_id']}")
    print(
        f"Trace hash: {'matches' if report['trace']['match'] else 'MISMATCH'}; "
        f"evidence OK {c['evidence_ok']}, MODIFIED {c['evidence_modified']}, "
        f"MISSING {c['evidence_missing']}, UNSAFE {c['evidence_unsafe']}; "
        f"steps proven {c['steps_proven']}/{c['steps_total']}"
    )
    for x in report["evidence"]:
        if x["status"] != "OK":
            print(f"  {x['status']}: {x['ref']} (step {x['step_id']})")
    for step_id, s in report["steps"].items():
        if not s["proven"]:
            print(f"  UNPROVEN: step {step_id} — {s['gap']}")
    for ref in report["unlisted_refs"]:
        print(f"  UNLISTED: trace references {ref}, manifest does not")
    return {
        "VERIFIED": EXIT_VERIFIED,
        "GAPS": EXIT_GAPS,
        "TAMPERED": EXIT_TAMPERED,
    }[report["verdict"]]


if __name__ == "__main__":
    raise SystemExit(main())
