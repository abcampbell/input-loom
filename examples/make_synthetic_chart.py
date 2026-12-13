"""Generate one labeled synthetic visual diagnostic, never real market data.

Optional dependency for this example only: Pillow. Core engine remains stdlib-only.
Usage: python examples/make_synthetic_chart.py --output PATH_TO_NEW_DIRECTORY
"""

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, __version__ as pillow_version


PRICE = [110, 113, 111, 108, 102, 107, 111, 108, 103, 99, 104, 109, 112]
INDICATOR = [55, 65, 58, 42, 22, 38, 56, 48, 40, 34, 47, 59, 63]


def font(size):
    for name in ("DejaVuSans.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default()


def generate(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    image = Image.new("RGB", (1100, 790), "white")
    draw = ImageDraw.Draw(image)
    draw.text((65, 20), "SYNTHETIC CHART - generated values, not market data",
              font=font(25), fill="#172b3a")
    draw.text((65, 55), "Two series at the same numbered bars. No trading outcome is represented.",
              font=font(18), fill="#425466")

    def panel(values, top, bottom, low, high, ticks, title, color):
        left, right = 85, 1040
        draw.text((left, top - 35), title, font=font(21), fill="#172b3a")
        for tick in ticks:
            y = bottom - (tick - low) / (high - low) * (bottom - top)
            draw.line((left, y, right, y), fill="#dce3e8", width=1)
            draw.text((32, y - 10), str(tick), font=font(16), fill="#425466")
        points = []
        for i, value in enumerate(values):
            x = left + i / (len(values) - 1) * (right - left)
            y = bottom - (value - low) / (high - low) * (bottom - top)
            points.append((x, y))
            draw.line((x, top, x, bottom), fill="#eef1f4", width=1)
            draw.text((x - 7, bottom + 12), str(i + 1), font=font(16), fill="#425466")
        draw.line((left, top, left, bottom, right, bottom), fill="#425466", width=2)
        draw.line(points, fill=color, width=4)
        for x, y in points:
            draw.ellipse((x - 4, y - 4, x + 4, y + 4), fill=color)

    panel(PRICE, 145, 365, 95, 115, range(95, 116, 5), "Price (arbitrary units)", "#165ba6")
    panel(INDICATOR, 465, 685, 10, 70, range(10, 71, 10),
          "Indicator (arbitrary units)", "#a53d16")
    draw.text((420, 735), "Bar number (shared timeline)", font=font(20), fill="#172b3a")
    image.save(output / "chart.png")
    reference = {
        "schema_version": 1, "synthetic": True, "bars": list(range(1, 14)),
        "price": PRICE, "indicator": INDICATOR,
        "target_bars": [5, 10], "expected_price_direction": "lower",
        "expected_indicator_direction": "higher",
        "notes": "Generator reference, withheld from model inputs. Not market data or human labels.",
    }
    context = {
        "provenance_schema_version": 1,
        "source": {"synthetic": True, "creator": "Input Loom diagnostic generator",
                   "generator": "examples/make_synthetic_chart.py",
                   "generator_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                   "pillow_version": pillow_version,
                   "underlying_data_source": "Fixed invented values embedded in generator",
                   "market_episode_group": "synthetic-two-lows-v1"},
        "rights": {"image_license": "generated locally; no third-party chart used",
                   "underlying_data_terms": "Invented values; no third-party series used",
                   "local_inference": "permitted for this project-generated diagnostic",
                   "hosted_inference": "not assessed", "training": "not assessed",
                   "redistribute_image": "operator decides for this locally generated diagnostic"},
        "notes": "Synthetic diagnostic. Does not establish performance on real charts.",
    }
    for name, record in (("reference.json", reference), ("context.json", context)):
        (output / name).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"image": str((output / "chart.png").resolve()),
                      "context": str((output / "context.json").resolve()),
                      "reference": str((output / "reference.json").resolve())}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    generate(parser.parse_args().output)
