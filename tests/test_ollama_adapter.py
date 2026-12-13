import base64
import http.server
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

from chart_punter.engine import Store
import test_engine as fixtures


class OllamaAdapterTests(unittest.TestCase):
    def test_native_image_thinking_text_and_failures_keep_provider_evidence(self):
        success = ('{"model":"reported-model","message":{"content":"A visible low"},'
                   '"done":true,"done_reason":"stop"}\n')
        served = [success]
        captured = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                captured["path"] = self.path
                captured["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(served[0].encode())

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                image = root / "chart.png"
                image.write_bytes(fixtures.png())
                prompt = root / "prompt.txt"
                prompt.write_text("Compare the lows", encoding="utf-8")
                store = Store(root / "records")
                case = store.add(image)
                command = [sys.executable, str(fixtures.PROJECT / "examples/ollama_adapter.py"),
                           "--endpoint", f"http://127.0.0.1:{server.server_port}/api/chat",
                           "--model", "requested-model", "--think", "false"]
                record = store.run(case["case_id"], prompt, command)
                self.assertEqual(record["status"], "succeeded")
                folder = store.root / "runs" / record["run_id"]
                response = json.loads((folder / "response.json").read_text(encoding="utf-8"))
                self.assertEqual(response["raw_response"], success)
                self.assertEqual(response["metadata"]["model"], "reported-model")
                self.assertEqual(response["metadata"]["requested_model"], "requested-model")
                self.assertEqual(captured["path"], "/api/chat")
                self.assertIs(captured["body"]["think"], False)
                self.assertIs(captured["body"]["stream"], False)
                self.assertEqual(captured["body"]["messages"][0]["content"], "Compare the lows")
                self.assertEqual(base64.b64decode(captured["body"]["messages"][0]["images"][0]),
                                 image.read_bytes())
                for invalid in ("not JSON",
                                '{"message":{"content":""},"done":true}',
                                '{"message":{"content":"partial"},"done":true,"done_reason":"length"}'):
                    served[0] = invalid
                    record = store.run(case["case_id"], prompt, command)
                    self.assertEqual(record["status"], "failed")
                    folder = store.root / "runs" / record["run_id"]
                    self.assertEqual((folder / "stdout.bin").read_bytes(), invalid.encode())
                    self.assertFalse((folder / "response.json").exists())
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
