import base64
import contextlib
import http.server
import importlib.util
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zlib

from chart_punter.engine import Store, digest


PROJECT = Path(__file__).resolve().parents[1]


def png(pixel=b"\xff\xff\xff"):
    def chunk(kind, data):
        value = kind + data
        return struct.pack(">I", len(data)) + value + struct.pack(">I", zlib.crc32(value))
    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00" + pixel)) + chunk(b"IEND", b""))


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="chart-punter-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = Store(self.root / "records")
        self.image = self.root / "chart with spaces.png"
        self.image.write_bytes(png())
        self.case = self.store.add(self.image, {"source": "synthetic plumbing fixture"})
        self.prompt = self.root / "prompt.txt"
        self.prompt.write_bytes("Observe this.\r\nThen say café.\n".encode("utf-8"))

    def run_adapter(self, code=None, **kwargs):
        command = ([sys.executable, "-c", code] if code is not None else
                   [sys.executable, str(PROJECT / "examples" / "fixture_adapter.py")])
        return self.store.run(self.case["case_id"], self.prompt, command, **kwargs)

    def test_original_is_preserved_and_readding_does_not_rewrite_context(self):
        with self.assertRaisesRegex(ValueError, "different context"):
            self.store.add(self.image, {"source": "different context"})
        case = self.store.add(self.image)
        self.assertEqual(case, self.case)
        original = self.store.root / "cases" / case["case_id"] / case["image_file"]
        self.image.write_bytes(png(b"\x00\x00\x00"))
        self.assertEqual(original.read_bytes(), png())
        self.assertNotEqual(digest(self.image.read_bytes()), case["image_sha256"])

    def test_invalid_context_does_not_poison_import(self):
        self.image.write_bytes(png(b"\x00\x00\x00"))
        identifier = digest(self.image.read_bytes())
        with self.assertRaisesRegex(ValueError, "valid JSON values"):
            self.store.add(self.image, {"number": float("nan")})
        self.assertFalse((self.store.root / "cases" / identifier).exists())
        self.assertEqual(self.store.add(self.image, {"number": 1})["case_id"], identifier)

    def test_exact_prompt_and_output_are_saved(self):
        record = self.run_adapter(label="first")
        folder = self.store.root / "runs" / record["run_id"]
        self.assertEqual(record["status"], "succeeded")
        self.assertEqual((folder / "prompt.txt").read_bytes(), self.prompt.read_bytes())
        request = json.loads((folder / "request.json").read_text(encoding="utf-8"))
        self.assertTrue(Path(request["image_path"]).is_absolute())
        self.assertEqual(request["prompt"].encode("utf-8"), self.prompt.read_bytes())
        raw = (folder / "stdout.bin").read_bytes()
        response = json.loads((folder / "response.json").read_text(encoding="utf-8"))
        self.assertEqual(json.loads(raw), response)
        self.assertTrue(response["metadata"]["synthetic"])

    def test_failure_keeps_stdout_stderr_and_run_identity(self):
        record = self.run_adapter("import sys; print('partial', flush=True); "
                                  "print('failure detail', file=sys.stderr); sys.exit(7)")
        folder = self.store.root / "runs" / record["run_id"]
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["returncode"], 7)
        self.assertIn(b"partial", (folder / "stdout.bin").read_bytes())
        self.assertIn(b"failure detail", (folder / "stderr.bin").read_bytes())
        self.assertFalse((folder / "response.json").exists())
        self.assertEqual(json.loads((folder / "run.json").read_text())["status"], "failed")

    def test_timeout_keeps_partial_output(self):
        record = self.run_adapter("import time; print('started', flush=True); time.sleep(5)",
                                  timeout=0.5)
        folder = self.store.root / "runs" / record["run_id"]
        self.assertEqual(record["error_kind"], "timeout")
        self.assertIn(b"started", (folder / "stdout.bin").read_bytes())

    def test_malformed_output_is_a_failed_record(self):
        for value in ("not JSON", '{"text": 3}', '{"text":"ok","metadata":[]}'):
            with self.subTest(value=value):
                record = self.run_adapter(f"print({value!r})")
                folder = self.store.root / "runs" / record["run_id"]
                self.assertEqual(record["status"], "failed")
                self.assertIn(value.encode(), (folder / "stdout.bin").read_bytes())

    def test_missing_command_is_saved_as_failure(self):
        record = self.store.run(self.case["case_id"], self.prompt,
                                [str(self.root / "missing-executable")])
        self.assertEqual(record["status"], "failed")
        self.assertTrue((self.store.root / "runs" / record["run_id"] / "stderr.bin").exists())

    def test_interrupt_is_saved_as_failed(self):
        with patch("chart_punter.engine.subprocess.run", side_effect=KeyboardInterrupt):
            record = self.run_adapter()
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["error_kind"], "interrupted")
        self.assertIn("finished_at", record)

    def test_reviews_append_and_comparison_contains_both_outputs(self):
        first = self.run_adapter(label="First attempt")
        self.prompt.write_text("A changed question", encoding="utf-8")
        second = self.run_adapter(label="Second attempt")
        a = self.store.review(first["run_id"], author="Reader", comment="Needs evidence")
        b = self.store.review(first["run_id"], author="Reader", comment="Add a closer look")
        self.assertNotEqual(a["review_id"], b["review_id"])
        self.assertEqual(len(list((self.store.root / "reviews").glob("*.json"))), 2)
        report = self.store.compare(first["run_id"], second["run_id"])
        self.assertIn("Needs evidence", report)
        self.assertIn("Add a closer look", report)
        self.assertIn("First attempt", report)
        self.assertIn("Second attempt", report)
        self.assertIn("A changed question", report)
        self.assertIn("Adapter command:", report)
        self.assertIn('"synthetic": true', report)

    def test_comparison_rejects_different_images(self):
        first = self.run_adapter()
        self.image.write_bytes(png(b"\x00\x00\x00"))
        other = self.store.add(self.image)
        second = self.store.run(other["case_id"], self.prompt,
                                [sys.executable, str(PROJECT / "examples" / "fixture_adapter.py")])
        with self.assertRaisesRegex(ValueError, "same original image"):
            self.store.compare(first["run_id"], second["run_id"])

    def test_tampered_stored_image_is_rejected(self):
        original = self.store.root / "cases" / self.case["case_id"] / self.case["image_file"]
        original.write_bytes(png(b"\x00\x00\x00"))
        with self.assertRaisesRegex(ValueError, "digest"):
            self.run_adapter()

    def test_adapter_gets_its_own_copy_and_mutation_preserves_original(self):
        code = ("import json,sys; from pathlib import Path; r=json.load(sys.stdin); "
                "Path(r['image_path']).write_bytes(b'mutated'); print(json.dumps({'text':'answer'}))")
        record = self.run_adapter(code)
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["error_kind"], "input_integrity")
        original = self.store.root / "cases" / self.case["case_id"] / self.case["image_file"]
        self.assertEqual(original.read_bytes(), png())
        folder = self.store.root / "runs" / record["run_id"]
        request = json.loads((folder / "request.json").read_text(encoding="utf-8"))
        self.assertEqual(Path(request["image_path"]).parent, folder)
        self.assertEqual(self.run_adapter()["status"], "succeeded")

    def test_cli_add_run_failure_exit_and_identifiers(self):
        base = [sys.executable, "-m", "chart_punter", "--store", str(self.store.root)]
        added = subprocess.run(base + ["add", str(self.image)], capture_output=True, check=True)
        self.assertEqual(json.loads(added.stdout)["case_id"], self.case["case_id"])
        failed = subprocess.run(base + ["run", "--case", self.case["case_id"], "--prompt",
                                       str(self.prompt), "--", sys.executable, "-c", "print('bad')"],
                                capture_output=True)
        self.assertEqual(failed.returncode, 1)
        self.assertEqual(json.loads(failed.stdout)["status"], "failed")


class HttpAdapterTests(unittest.TestCase):
    def test_actual_http_shape_image_bytes_text_and_raw_response(self):
        spec = importlib.util.spec_from_file_location(
            "chat_adapter", PROJECT / "examples" / "chat_completions_adapter.py")
        adapter = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(adapter)
        captured = {}
        raw_response = ('{ "model": "returned-model", "choices": [{"message": '
                        '{"content": "Observed example"}, "finish_reason": "stop"}], "usage": {} }\n')
        served = [raw_response]

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                captured["path"] = self.path
                captured["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                captured["auth"] = self.headers.get("Authorization")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(served[0].encode())

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as temp, patch.dict(
                    "os.environ", {"CHART_PUNTER_API_KEY": "fixture-key"}):
                image = Path(temp) / "fixture.png"
                image.write_bytes(png())
                result = adapter.call_endpoint(
                    {"image_path": str(image), "prompt": "What is visible?"},
                    f"http://127.0.0.1:{server.server_port}/v1/chat/completions", "chosen-model",
                    reasoning_effort="none")
                for malformed in (
                        "not JSON", '{"choices": []}',
                        '{"choices":[{"message":{"content":""},"finish_reason":"stop"}]}',
                        '{"choices":[{"message":{"content":"partial"},"finish_reason":"length"}]}'):
                    served[0] = malformed
                    captured_bytes = io.BytesIO()
                    captured_text = io.TextIOWrapper(captured_bytes, encoding="utf-8")
                    with contextlib.redirect_stdout(captured_text), self.assertRaisesRegex(
                            ValueError, "invalid chat-completions"):
                        adapter.call_endpoint(
                            {"image_path": str(image), "prompt": "What is visible?"},
                            f"http://127.0.0.1:{server.server_port}/v1/chat/completions", "chosen-model",
                            reasoning_effort="none")
                    self.assertEqual(captured_bytes.getvalue(), malformed.encode())
            self.assertEqual(result["text"], "Observed example")
            self.assertEqual(result["raw_response"], raw_response)
            self.assertEqual(result["metadata"]["model"], "returned-model")
            self.assertEqual(result["metadata"]["requested_model"], "chosen-model")
            self.assertEqual(captured["auth"], "Bearer fixture-key")
            self.assertEqual(captured["body"]["reasoning_effort"], "none")
            content = captured["body"]["messages"][0]["content"]
            self.assertEqual(content[0]["text"], "What is visible?")
            data_url = content[1]["image_url"]["url"]
            self.assertEqual(base64.b64decode(data_url.split(",")[1]), png())
            self.assertNotIn("fixture-key", json.dumps(result))
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
