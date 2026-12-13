import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

import test_engine as engine_fixtures


spec = importlib.util.spec_from_file_location(
    "check_store", engine_fixtures.PROJECT / "scripts" / "check_store.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class StoreAuditTests(unittest.TestCase):
    def setUp(self):
        # Reuse fixture setup without inheriting/rerunning EngineTests.
        engine_fixtures.EngineTests.setUp(self)

    run_adapter = engine_fixtures.EngineTests.run_adapter

    def test_completed_evidence_passes_and_audit_is_read_only(self):
        run = self.run_adapter()
        self.store.review(run["run_id"], author="Tester", comment="Plumbing check")
        before = {p: p.read_bytes() for p in self.store.root.rglob("*") if p.is_file()}
        report = audit.audit_store(self.store.root)
        self.assertEqual(report["issues"], [])
        self.assertEqual(report["counts"], {"cases": 1, "runs": 1, "reviews": 1})
        self.assertEqual(before, {p: p.read_bytes() for p in self.store.root.rglob("*") if p.is_file()})

    def test_unfinished_and_partial_records_are_visible_without_repair(self):
        run = self.run_adapter()
        path = self.store.root / "runs" / run["run_id"] / "run.json"
        run["status"] = "running"
        run.pop("finished_at")
        path.write_text(json.dumps(run), encoding="utf-8")
        partial = self.store.root / "runs" / ("a" * 32)
        partial.mkdir()
        before = path.read_bytes()
        report = audit.audit_store(self.store.root)
        self.assertEqual(len(report["issues"]), 2)
        self.assertTrue(any("Unfinished record" in item["message"] for item in report["issues"]))
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((partial / "run.json").exists())

    def test_tampered_evidence_is_reported(self):
        run = self.run_adapter()
        prompt = self.store.root / "runs" / run["run_id"] / "prompt.txt"
        prompt.write_text("changed after the run", encoding="utf-8")
        report = audit.audit_store(self.store.root)
        self.assertTrue(any("Digest mismatch" in item["message"] for item in report["issues"]))

    def test_legacy_empty_success_is_flagged_without_changing_it(self):
        run = self.run_adapter()
        path = self.store.root / "runs" / run["run_id"] / "response.json"
        response = json.loads(path.read_text(encoding="utf-8"))
        response["text"] = ""
        path.write_text(json.dumps(response), encoding="utf-8")
        before = path.read_bytes()
        report = audit.audit_store(self.store.root)
        self.assertTrue(any("empty answer" in item["message"] for item in report["issues"]))
        self.assertEqual(path.read_bytes(), before)

    def test_missing_store_is_not_created(self):
        with tempfile.TemporaryDirectory() as temp:
            missing = Path(temp) / "missing"
            self.assertTrue(audit.audit_store(missing)["issues"])
            self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
