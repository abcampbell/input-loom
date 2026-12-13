import base64
import http.server
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from chart_punter.bundles import prepare, verified_bundle
from chart_punter.audit import audit_store
from chart_punter.engine import read_json
from chart_punter.experiments import compare_attempts, experiment, profiles_from, review_attempt, run_one
from chart_punter.intake import scout
from chart_punter.research import advise, capture_api, export_dataset
from chart_punter.transport import SameAuthorityRedirect
import urllib.request
import test_engine as fixtures


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "input repo"
        self.source.mkdir()
        self.store = self.root / "store"
        (self.source / "chart.png").write_bytes(fixtures.png())
        (self.source / "series.csv").write_text("date,price,code\n2026-01-01,10.2,001\n2026-01-02,9.8,002\n", encoding="utf-8")
        (self.source / "dashboard.html").write_text("<h1>Export</h1><p>Visible text</p><script>SECRET SCRIPT TEXT</script>", encoding="utf-8")
        (self.source / "lines.json").write_text('{"points":[[1,2],[3,4]]}', encoding="utf-8")
        (self.source / "reference.json").write_text('{"answer":"should not leak"}', encoding="utf-8")
        (self.source / "api.json").write_text('{"openapi":"3.0.0","paths":{}}', encoding="utf-8")
        (self.source / ".env").write_text("API_KEY=not-for-models", encoding="utf-8")
        (self.source / "settings.json").write_text('{"api_key":"do-not-send-this-value"}', encoding="utf-8")
        self.prompt = self.root / "prompt.txt"
        self.prompt.write_bytes("Describe the inputs.\r\nKeep café.\n".encode())
        self.matrix = self.root / "models.json"
        self.fixture = {"id": "fixture", "provider": "fixture", "model": "fixture", "enabled": True,
                        "supports_images": True}
        self.write_profiles([self.fixture])

    def write_profiles(self, profiles):
        self.matrix.write_text(json.dumps({"schema_version": 1, "profiles": profiles}), encoding="utf-8")

    def inventory(self):
        value = scout(self.store, str(self.source))
        self.assertEqual(value["status"], "completed", value.get("error"))
        return value

    def bundle(self, only_image=False):
        scan = self.inventory()
        ids = [a["asset_id"] for a in scan["assets"] if a["kind"] == "image"] if only_image else []
        result = prepare(self.store, scan["inventory_id"], asset_ids=ids)
        self.assertEqual(result["status"], "prepared")
        return result

    def test_scout_classification_exclusions_and_no_execution(self):
        (self.source / "danger.py").write_text("raise Exception('never run')", encoding="utf-8")
        scan = self.inventory()
        by_name = {a["path"]: a for a in scan["assets"]}
        self.assertNotIn(".env", by_name)
        self.assertEqual(by_name["settings.json"]["readiness"], "sensitive")
        self.assertEqual(by_name["api.json"]["readiness"], "capture_required")
        self.assertEqual(by_name["lines.json"]["role"], "annotation")
        self.assertEqual(by_name["reference.json"]["role"], "feedback_or_reference")
        self.assertEqual(by_name["series.csv"]["kind"], "time_series")
        self.assertEqual(by_name["danger.py"]["readiness"], "unsupported")

    def test_prepare_originals_recipes_no_reference_and_explicit_truncation(self):
        scan = self.inventory()
        result = prepare(self.store, scan["inventory_id"], max_rows=1)
        folder, _ = verified_bundle(self.store, result["bundle_id"])
        self.assertEqual(len(result["inputs"]), 3)
        self.assertTrue(all(x["role"] == "input" for x in result["sources"]))
        table = next(x for x in result["inputs"] if x["recipe"]["kind"] == "time_series")
        self.assertTrue(table["recipe"]["truncated"])
        self.assertIn('"001"', (folder / table["file"]).read_text())
        self.assertIn("EXPLICITLY TRUNCATED", (folder / table["file"]).read_text())
        html = next(x for x in result["inputs"] if x["recipe"]["kind"] == "dashboard_export")
        self.assertNotIn("SCRIPT", (folder / html["file"]).read_text())
        self.assertEqual((self.source / "chart.png").read_bytes(), fixtures.png())

    def test_annotation_and_reference_need_explicit_selection(self):
        scan = self.inventory()
        for name, option in (("lines.json", "include_annotations"), ("reference.json", "allow_reference")):
            identifier = next(a["asset_id"] for a in scan["assets"] if a["path"] == name)
            with self.assertRaises(ValueError):
                prepare(self.store, scan["inventory_id"], asset_ids=[identifier])
            result = prepare(self.store, scan["inventory_id"], asset_ids=[identifier], **{option: True})
            self.assertEqual(result["status"], "prepared")

    def test_changed_source_and_tampered_bundle_are_not_reinterpreted(self):
        scan = self.inventory()
        asset = next(a for a in scan["assets"] if a["kind"] == "image")
        (self.source / "chart.png").write_bytes(fixtures.png(b"\x00\x00\x00"))
        failed = prepare(self.store, scan["inventory_id"], asset_ids=[asset["asset_id"]])
        self.assertEqual(failed["status"], "failed")
        self.assertIn("changed since intake", failed["error"])
        bundle = self.bundle(True)
        path = self.store / "bundles" / bundle["bundle_id"] / bundle["inputs"][0]["file"]
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "evidence changed"):
            verified_bundle(self.store, bundle["bundle_id"])

    @unittest.skipUnless(shutil.which("git"), "Git not installed")
    def test_gitignore_and_scan_limit(self):
        subprocess.run(["git", "init", str(self.source)], capture_output=True, check=True)
        (self.source / ".gitignore").write_text("ignored.csv\n", encoding="utf-8")
        (self.source / "ignored.csv").write_text("private,value\n", encoding="utf-8")
        self.assertNotIn("ignored.csv", [a["path"] for a in self.inventory()["assets"]])
        scan = scout(self.store, str(self.source), max_files=1)
        self.assertTrue(scan["truncated"])

    def test_fixture_matrix_snapshots_inputs_and_exact_prompt(self):
        bundle = self.bundle()
        summary = experiment(self.store, bundle["bundle_id"], self.prompt, self.matrix)
        self.assertEqual(summary["status"], "completed")
        folder = self.store / "attempts" / summary["attempts"][0]["attempt_id"]
        self.assertEqual((folder / "prompt.txt").read_bytes(), self.prompt.read_bytes())
        self.assertEqual(read_json(folder / "request.json")["schema_version"], 2)
        self.assertIn("FIXTURE ONLY", (folder / "interpretation.txt").read_text())
        self.assertTrue((self.store / "experiments" / summary["experiment_id"] / "report.md").is_file())

    def test_hosted_gate_and_modality_failure_are_saved(self):
        bundle = self.bundle(True)
        profile = {"id": "closed", "provider": "openai", "model": "test", "supports_images": True}
        result = run_one(self.store, bundle["bundle_id"], self.prompt, profile)
        self.assertEqual(result["status"], "failed")
        self.assertIn("allow-hosted", result["error"])
        profile = {**self.fixture, "supports_images": False}
        result = run_one(self.store, bundle["bundle_id"], self.prompt, profile)
        self.assertEqual(result["status"], "failed")
        self.assertIn("image support", result["error"])

    def test_interrupt_preserves_attempt_and_stops_remaining_profiles(self):
        bundle = self.bundle(True)
        self.write_profiles([self.fixture, {**self.fixture, "id": "second"}])
        with patch("chart_punter.experiments.subprocess.run", side_effect=KeyboardInterrupt) as adapter:
            result = experiment(self.store, bundle["bundle_id"], self.prompt, self.matrix)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(adapter.call_count, 1)
        self.assertEqual(len(result["attempts"]), 1)
        self.assertIn("remaining profiles", result["error"])
        folder = self.store / "attempts" / result["attempts"][0]["attempt_id"]
        self.assertEqual(read_json(folder / "attempt.json")["error_kind"], "interrupted")
        self.assertTrue((folder / "stdout.bin").is_file())

    def test_credentials_rejected_in_matrix(self):
        self.write_profiles([{**self.fixture, "api_key": "bad"}])
        with self.assertRaisesRegex(ValueError, "credentials"):
            profiles_from(self.matrix)
        self.write_profiles([{**self.fixture, "endpoint": "https://user:secret@example.com/api"}])
        with self.assertRaisesRegex(ValueError, "credentials"):
            profiles_from(self.matrix)

    def test_audit_and_comparison_reject_changed_evidence(self):
        bundle = self.bundle(True)
        first = run_one(self.store, bundle["bundle_id"], self.prompt, self.fixture)
        second = run_one(self.store, bundle["bundle_id"], self.prompt, self.fixture)
        before = (self.store / "attempts" / first["attempt_id"] / "response.json").read_bytes()
        a = review_attempt(self.store, first["attempt_id"], author="Reader", comment="Inspect the color")
        b = review_attempt(self.store, first["attempt_id"], author="Reader", comment="A separate observation")
        self.assertNotEqual(a["review_id"], b["review_id"])
        self.assertEqual((self.store / "attempts" / first["attempt_id"] / "response.json").read_bytes(), before)
        report = compare_attempts(self.store, first["attempt_id"], second["attempt_id"])
        self.assertIn("not correctness", report)
        self.assertIn("A separate observation", report)
        self.assertEqual(audit_store(self.store)["issues"], [])
        path = self.store / "attempts" / first["attempt_id"] / "inputs/000.png"
        path.write_bytes(b"mutated")
        self.assertTrue(any("digest mismatch" in x["message"] for x in audit_store(self.store)["issues"]))

    def test_local_directory_without_git_and_invalid_remote_pointers(self):
        with patch("chart_punter.intake.shutil.which", return_value=None):
            scan = self.inventory()
            self.assertIsNone(scan["git_commit"])
        for pointer in ("http://example.com/repo.git", "https://user:pass@example.com/repo.git", "https://example.com/repo?token=secret"):
            result = scout(self.store, pointer)
            self.assertEqual(result["status"], "failed")

    def test_no_credential_redirect_and_no_api_credentials_in_urls(self):
        request = urllib.request.Request("https://one.example/data", headers={"Authorization": "Bearer private"})
        with self.assertRaisesRegex(ValueError, "Cross-authority"):
            SameAuthorityRedirect().redirect_request(request, None, 302, "redirect", {}, "https://two.example/data")
        with self.assertRaisesRegex(ValueError, "token"):
            capture_api(self.store, "https://one.example/data?api_key=private")

    def test_comparison_rejects_different_prepared_inputs(self):
        first_bundle = self.bundle(True)
        first = run_one(self.store, first_bundle["bundle_id"], self.prompt, self.fixture)
        (self.source / "chart.png").write_bytes(fixtures.png(b"\x00\x00\x00"))
        second_bundle = self.bundle(True)
        second = run_one(self.store, second_bundle["bundle_id"], self.prompt, self.fixture)
        with self.assertRaisesRegex(ValueError, "identical prepared"):
            compare_attempts(self.store, first["attempt_id"], second["attempt_id"])

    def test_partial_and_unfinished_research_records_are_reported(self):
        bundle = self.bundle(True)
        attempt = run_one(self.store, bundle["bundle_id"], self.prompt, self.fixture)
        path = self.store / "attempts" / attempt["attempt_id"] / "attempt.json"
        attempt["status"] = "running"
        path.write_text(json.dumps(attempt), encoding="utf-8")
        (self.store / "attempts" / ("a" * 32)).mkdir()
        before = path.read_bytes()
        issues = audit_store(self.store)["issues"]
        self.assertEqual(len(issues), 2)
        self.assertTrue(any("Unfinished" in x["message"] for x in issues))
        self.assertEqual(path.read_bytes(), before)

    def test_symlink_escape_is_not_read(self):
        target = self.root / "private.txt"
        target.write_text("do not read", encoding="utf-8")
        try:
            (self.source / "linked.txt").symlink_to(target)
        except OSError:
            self.skipTest("Symlinks not permitted on this machine")
        scan = self.inventory()
        self.assertNotIn("linked.txt", [a["path"] for a in scan["assets"]])

    def test_cli_offline_demo(self):
        result = subprocess.run([sys.executable, str(fixtures.PROJECT / "examples/run_demo.py"),
                                 "--output", str(self.root / "demo")], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr.decode())
        summary = json.loads(result.stdout)
        self.assertEqual(summary["audit_issues"], [])
        self.assertFalse(summary["model_inference_performed"])
        self.assertTrue(Path(summary["comparison"]).is_file())

    def test_model_advice_does_not_read_data_or_rewrite_inventory(self):
        scan = self.inventory()
        inventory_path = self.store / "inventories" / scan["inventory_id"] / "inventory.json"
        before = inventory_path.read_bytes()
        summary = advise(self.store, scan["inventory_id"], self.matrix, "fixture")
        self.assertEqual(summary["status"], "completed")
        request = read_json(self.store / "attempts" / summary["attempts"][0]["attempt_id"] / "request.json")
        text = Path(request["inputs"][0]["path"]).read_text()
        self.assertNotIn("should not leak", text)
        self.assertNotIn("do-not-send-this-value", text)
        self.assertEqual(inventory_path.read_bytes(), before)

    def test_dataset_permissions_group_and_identical_input_leakage(self):
        bundle = self.bundle(True)
        labels = self.root / "labels.jsonl"
        row = {"bundle_id": bundle["bundle_id"], "question": "What color?", "answer": "white",
               "group_id": "synthetic-control", "split": "train", "label_origin": "synthetic",
               "rights": {"training": "permitted", "evidence": "project-generated test"}}
        labels.write_text(json.dumps(row) + "\n", encoding="utf-8")
        result = export_dataset(self.store, labels, self.root / "dataset")
        self.assertFalse(result["training_executed"])
        exported = json.loads((self.root / "dataset/examples.jsonl").read_text())
        self.assertEqual(exported["label_origin"], "synthetic")
        labels.write_text(json.dumps(row) + "\n" + json.dumps({**row, "split": "test"}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Group leakage"):
            export_dataset(self.store, labels, self.root / "leak")
        labels.write_text(json.dumps(row) + "\n" + json.dumps({**row, "group_id": "other", "split": "test"}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Identical-input leakage"):
            export_dataset(self.store, labels, self.root / "leak")
        labels.write_text(json.dumps({**row, "rights": {}}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "permission"):
            export_dataset(self.store, labels, self.root / "no-permission")


class HTTPWorkflowTests(unittest.TestCase):
    def test_all_provider_payloads_final_answers_and_raw_failures(self):
        responses = {
            "openai": {"status": "completed", "model": "reported", "output": [{"type": "message", "content": [{"type": "output_text", "text": "red"}]}]},
            "anthropic": {"model": "reported", "stop_reason": "end_turn", "content": [{"type": "text", "text": "red"}]},
            "ollama": {"model": "reported", "done": True, "done_reason": "stop", "message": {"content": "red"}},
            "chat": {"model": "reported", "choices": [{"finish_reason": "stop", "message": {"content": "red"}}]}}
        served = [b""]
        captured = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                captured["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                captured["headers"] = dict(self.headers)
                self.send_response(200)
                self.end_headers()
                self.wfile.write(served[0])

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"price":12.25}')

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
                    "OPENAI_API_KEY": "test-key", "ANTHROPIC_API_KEY": "test-key"}):
                root = Path(temp)
                source = root / "data"
                source.mkdir()
                (source / "image.png").write_bytes(fixtures.png(b"\xff\x00\x00"))
                (source / "data.csv").write_text("value\n12.25\n", encoding="utf-8")
                store = root / "records"
                inventory = scout(store, str(source))
                bundle = prepare(store, inventory["inventory_id"])
                prompt = root / "prompt.txt"
                prompt.write_text("What color?", encoding="utf-8")
                endpoint = f"http://127.0.0.1:{server.server_port}/api"
                for provider, response in responses.items():
                    with self.subTest(provider=provider):
                        served[0] = (json.dumps(response) + "\n").encode()
                        profile = {"id": provider, "provider": provider, "model": "requested",
                                   "endpoint": endpoint, "supports_images": True, "think": "false"}
                        record = run_one(store, bundle["bundle_id"], prompt, profile, allow_hosted=True)
                        self.assertEqual(record["status"], "succeeded", record.get("error"))
                        folder = store / "attempts" / record["attempt_id"]
                        output = read_json(folder / "response.json")
                        self.assertEqual(output["raw_response"].encode(), served[0])
                        self.assertEqual(output["metadata"]["model"], "reported")
                        self.assertNotIn("test-key", json.dumps(output))
                        body = captured["body"]
                        self.assertIn("12.25", json.dumps(body))
                        image = (source / "image.png").read_bytes()
                        if provider == "openai":
                            image_value = next(p["image_url"] for p in body["input"][0]["content"] if p["type"] == "input_image").split(",", 1)[1]
                            self.assertIs(body["store"], False)
                        elif provider == "anthropic":
                            image_value = next(p["source"]["data"] for p in body["messages"][0]["content"] if p["type"] == "image")
                            self.assertEqual(captured["headers"]["Anthropic-Version"], "2023-06-01")
                        elif provider == "ollama":
                            image_value = body["messages"][0]["images"][0]
                            self.assertIs(body["think"], False)
                        else:
                            image_value = next(p["image_url"]["url"] for p in body["messages"][0]["content"] if p["type"] == "image_url").split(",", 1)[1]
                        self.assertEqual(base64.b64decode(image_value), image)
                        served[0] = b'{"status":"incomplete","content":[],"done":true,"done_reason":"length","message":{"content":""},"choices":[{"finish_reason":"length","message":{"content":""}}]}'
                        failed = run_one(store, bundle["bundle_id"], prompt, profile, allow_hosted=True)
                        self.assertEqual(failed["status"], "failed")
                        self.assertEqual((store / "attempts" / failed["attempt_id"] / "stdout.bin").read_bytes(), served[0])
                capture = capture_api(store, endpoint)
                self.assertEqual(capture["status"], "captured")
                self.assertEqual(capture["content_type"], "application/json")
                self.assertEqual((store / "captures" / capture["capture_id"] / capture["data_file"]).read_bytes(), b'{"price":12.25}')
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
