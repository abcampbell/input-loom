"""Create a tiny PNG for plumbing checks. This is not a financial chart."""

import struct
from pathlib import Path
import zlib


def chunk(kind, data):
    payload = kind + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload))


def main():
    destination = Path(__file__).with_name("fixture.png")
    data = (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(b"\x00\xff\xff\xff\x00\x00\x00" * 2))
            + chunk(b"IEND", b""))
    if destination.exists():
        if destination.read_bytes() != data:
            raise FileExistsError(f"Refusing to replace a different file: {destination}")
        print(f"Using existing plumbing fixture: {destination}")
        return
    with destination.open("xb") as handle:
        handle.write(data)
    print(f"Created plumbing fixture: {destination}")


if __name__ == "__main__":
    main()
