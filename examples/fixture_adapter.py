"""OFFLINE PLUMBING FIXTURE. This script does not interpret chart images."""

import argparse
import hashlib
import json
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", default="first")
    args = parser.parse_args()
    request = json.load(sys.stdin)
    prompt_hash = hashlib.sha256(request["prompt"].encode("utf-8")).hexdigest()[:12]
    json.dump({
        "text": f"FIXTURE ONLY ({args.variant}): image {request['image_sha256'][:12]}, "
                f"prompt {prompt_hash}. No chart interpretation was performed.",
        "metadata": {"adapter": "fixture", "synthetic": True, "variant": args.variant},
    }, sys.stdout)


if __name__ == "__main__":
    main()
