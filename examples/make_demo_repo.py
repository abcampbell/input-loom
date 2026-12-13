"""Generate an invented mixed-data repository with Python's standard library.

The small red PNG is a color/input control, not a financial chart. No model is
called and no market data is downloaded. The directory must be new.
"""

import argparse
import json
from pathlib import Path
import struct
import zlib


def make_demo(output):
    root = Path(output)
    root.mkdir(parents=True, exist_ok=False)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress((b"\0" + b"\xff\0\0" * 64) * 64)) + chunk(b"IEND", b""))
    (root / "color-control.png").write_bytes(png)
    (root / "series.csv").write_text("date,price,indicator\n2026-01-01,102,22\n2026-01-02,99,34\n", encoding="utf-8")
    (root / "dashboard.html").write_text("<h1>Synthetic diagnostic</h1><p>Invented values only.</p><script>throw Error('never execute me');</script>", encoding="utf-8")
    records = {"api.json": {"openapi": "3.0.0", "info": {"title": "Example only"}, "paths": {}},
               "lines.json": {"image": "color-control.png", "points": [[0, 0], [1, 1]], "notes": "Illustrative annotation, not an answer"},
               "reference.json": {"answer": "red", "synthetic": True}}
    for name, value in records.items():
        (root / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
    (root / "line.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="100" height="100"><polyline points="5,90 50,20 95,70" fill="none" stroke="blue"/></svg>', encoding="utf-8")
    print(json.dumps({"demo_source": str(root.resolve()), "synthetic": True}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    make_demo(parser.parse_args().output)
