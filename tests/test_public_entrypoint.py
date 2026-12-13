import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


class PublicEntrypointTests(unittest.TestCase):
    def test_input_loom_alias_runs_scout_without_installation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "data"
            source.mkdir()
            (source / "series.csv").write_text("time,value\n1,2\n", encoding="utf-8")
            result = subprocess.run([sys.executable, "-m", "input_loom", "--store", str(root / "records"),
                                     "intake", str(source)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            self.assertEqual(json.loads(result.stdout)["status"], "completed")


if __name__ == "__main__":
    unittest.main()
