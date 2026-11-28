#!/usr/bin/env python3
"""Tests for plan_trace_verify.py (stdlib only)."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import plan_trace_verify as v


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Fixture:
    """A small, valid exported record: plan + trace + manifest + files."""

    def __init__(self, tmp):
        self.dir = Path(tmp)
        self.logs = self.dir / "logs"
        self.logs.mkdir()
        (self.logs / "a.log").write_bytes(b"step one ran\n")
        (self.logs / "b.log").write_bytes(b"step two ran\n")
        self.plan = {
            "id": "demo-plan",
            "goal": "Demo plan",
            "version": 2,
            "steps": [
                {"id": "s1", "action": "Do one thing", "tool": "run",
                 "reversible": True, "cost": 0.1},
                {"id": "s2", "action": "Do the risky thing", "tool": "send",
                 "reversible": False, "cost": 0.2},
            ],
        }
        self.trace_lines = [
            {"step_id": "s1", "ts": "2026-11-28T09:00:00Z",
             "modality": "text", "kind": "run", "ref": "logs/a.log"},
            {"step_id": "s2", "ts": "2026-11-28T09:01:00Z",
             "modality": "text", "kind": "send", "ref": "logs/b.log"},
            {"step_id": "s2", "ts": "2026-11-28T09:02:00Z",
             "modality": "image", "kind": "shot", "ref": "logs/b.log"},
        ]
        self.trace_path = self.dir / "trace.jsonl"
        self.trace_path.write_text(
            "\n".join(json.dumps(e) for e in self.trace_lines) + "\n"
        )
        self.plan_path = self.dir / "plan.json"
        self.plan_path.write_text(json.dumps(self.plan))
        self.manifest = {
            "tool": "plan-trace-export",
            "tool_version": "1.0.0",
            "rules_version": "1.0.0",
            "plan_id": "demo-plan",
            "plan_goal": "Demo plan",
            "generated_at": "2026-11-28T09:00:00Z",
            "verdict": "PROVEN",
            "trace_sha256": sha(self.trace_path.read_bytes()),
            "evidence": [
                {"step_id": "s1", "modality": "text", "ref": "logs/a.log",
                 "sha256": sha(b"step one ran\n"), "status": "present"},
                {"step_id": "s2", "modality": "text", "ref": "logs/b.log",
                 "sha256": sha(b"step two ran\n"), "status": "present"},
                {"step_id": "s2", "modality": "image", "ref": "logs/b.log",
                 "sha256": sha(b"step two ran\n"), "status": "present"},
            ],
            "steps": {
                "s1": {"covered": True, "events": 1, "gap": None,
                       "irreversible": False, "modalities": ["text"],
                       "verified_modalities": ["text"]},
                "s2": {"covered": True, "events": 2, "gap": None,
                       "irreversible": True, "modalities": ["image", "text"],
                       "verified_modalities": ["image", "text"]},
            },
        }
        self.manifest_path = self.dir / "manifest.json"
        self.manifest_path.write_text(json.dumps(self.manifest))

    def write_manifest(self):
        self.manifest_path.write_text(json.dumps(self.manifest))

    def run(self):
        return v.verify(
            str(self.manifest_path), str(self.trace_path),
            str(self.plan_path), str(self.dir),
        )


class TestVerify(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.fx = Fixture(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_good_record_verifies(self):
        report = self.fx.run()
        self.assertEqual(report["verdict"], "VERIFIED")
        self.assertEqual(report["counts"]["evidence_ok"], 3)
        self.assertTrue(report["trace"]["match"])
        self.assertEqual(v.main([str(self.fx.manifest_path),
                                 str(self.fx.trace_path),
                                 "--plan", str(self.fx.plan_path),
                                 "--base-dir", str(self.fx.dir)]), 0)

    def test_modified_evidence_is_tampered(self):
        (self.fx.logs / "a.log").write_bytes(b"step one ran, edited\n")
        report = self.fx.run()
        self.assertEqual(report["verdict"], "TAMPERED")
        self.assertEqual(report["evidence"][0]["status"], "MODIFIED")
        self.assertEqual(report["counts"]["evidence_modified"], 1)

    def test_edited_trace_is_tampered(self):
        self.fx.trace_path.write_text(
            self.fx.trace_path.read_text().replace("09:00:00", "09:00:01")
        )
        report = self.fx.run()
        self.assertEqual(report["verdict"], "TAMPERED")
        self.assertFalse(report["trace"]["match"])

    def test_deleted_evidence_is_a_gap_not_tampering(self):
        os.remove(self.fx.logs / "b.log")
        report = self.fx.run()
        self.assertEqual(report["verdict"], "GAPS")
        self.assertEqual(report["evidence"][1]["status"], "MISSING")
        self.assertEqual(report["counts"]["evidence_missing"], 2)

    def test_unsafe_ref_is_never_read(self):
        outside = Path(self.tmp.name) / "secret.txt"
        outside.write_bytes(b"do not read me\n")
        self.fx.manifest["evidence"].append({
            "step_id": "s1", "modality": "text", "ref": "../secret.txt",
            "sha256": sha(b"do not read me\n"), "status": "present"})
        self.fx.write_manifest()
        report = self.fx.run()
        self.assertEqual(report["verdict"], "GAPS")
        self.assertEqual(report["evidence"][-1]["status"], "UNSAFE")
        self.assertIsNone(report["evidence"][-1]["actual_sha256"])

    def test_irreversible_step_needs_two_verified_modalities(self):
        # Drop the image evidence for s2: only text remains verified.
        self.fx.manifest["evidence"] = self.fx.manifest["evidence"][:2]
        self.fx.write_manifest()
        report = self.fx.run()
        self.assertEqual(report["verdict"], "GAPS")
        self.assertFalse(report["steps"]["s2"]["proven"])
        self.assertIn("needs 2 verified", report["steps"]["s2"]["gap"])

    def test_step_with_no_verified_modality_is_unproven(self):
        os.remove(self.fx.logs / "a.log")
        report = self.fx.run()
        self.assertEqual(report["verdict"], "GAPS")
        self.assertFalse(report["steps"]["s1"]["proven"])
        self.assertEqual(report["steps"]["s1"]["gap"], "no verified modality")

    def test_bad_manifest_json_is_invalid(self):
        self.fx.manifest_path.write_text("{not json")
        code = v.main([str(self.fx.manifest_path), str(self.fx.trace_path)])
        self.assertEqual(code, 3)

    def test_manifest_from_another_tool_is_invalid(self):
        self.fx.manifest["tool"] = "some-other-exporter"
        self.fx.write_manifest()
        code = v.main([str(self.fx.manifest_path), str(self.fx.trace_path)])
        self.assertEqual(code, 3)

    def test_missing_manifest_file_is_invalid(self):
        code = v.main([str(self.fx.dir / "nope.json"), str(self.fx.trace_path)])
        self.assertEqual(code, 3)

    def test_trace_ref_missing_from_manifest_is_unlisted(self):
        extra = {"step_id": "s1", "ts": "2026-11-28T09:03:00Z",
                 "modality": "audio", "kind": "note", "ref": "logs/extra.log"}
        self.fx.trace_path.write_text(
            self.fx.trace_path.read_text() + json.dumps(extra) + "\n")
        # Re-record the trace hash so only the unlisted ref is at fault.
        self.fx.manifest["trace_sha256"] = sha(self.fx.trace_path.read_bytes())
        self.fx.write_manifest()
        report = self.fx.run()
        self.assertEqual(report["verdict"], "GAPS")
        self.assertEqual(report["unlisted_refs"], ["logs/extra.log"])


if __name__ == "__main__":
    unittest.main()
