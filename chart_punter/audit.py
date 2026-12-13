"""Read-only evidence audit after a restart or before handing off a local store.

Running records may still be active or may have been interrupted. Never rewrites
records, marks attempts failed, or retries adapters. Exit 1 means inspect issues.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re

from .bundles import verified_bundle
from .intake import safe_source


def audit_store(root):
    root = Path(root).resolve()
    report = {"store": str(root), "counts": {"cases": 0, "runs": 0, "reviews": 0},
              "runs": [], "issues": []}

    def issue(path, message):
        report["issues"].append({"path": str(path.relative_to(root)), "message": message})

    def read(path):
        record = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(record, dict) or record.get("schema_version") != 1:
            raise ValueError("Expected a supported schema_version 1 object")
        return record

    def matches(path, expected):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Digest mismatch: {path.name}")

    if not root.is_dir():
        issue(root, "Store directory does not exist")
        return report

    cases = set()
    runs = set()
    for kind in ("cases", "runs"):
        for folder in sorted((root / kind).glob("*")):
            if not folder.is_dir():
                continue
            report["counts"][kind] += 1
            path = folder / ("case.json" if kind == "cases" else "run.json")
            try:
                length = 64 if kind == "cases" else 32
                if not re.fullmatch(r"[a-f0-9]{%d}" % length, folder.name):
                    raise ValueError("Unexpected record directory identifier")
                record = read(path)
                if kind == "cases":
                    if record["case_id"] != folder.name or record["image_sha256"] != folder.name:
                        raise ValueError("Case identity differs from its directory")
                    if record["image_file"] not in ("original.png", "original.jpg", "original.webp"):
                        raise ValueError("Unexpected original image filename")
                    matches(folder / record["image_file"], record["image_sha256"])
                    cases.add(folder.name)
                    continue
                if record["run_id"] != folder.name:
                    raise ValueError("Run identity differs from its directory")
                runs.add(folder.name)
                status = record["status"]
                report["runs"].append({"run_id": folder.name, "status": status,
                                       "label": record.get("label", "")})
                if record["case_id"] not in cases:
                    raise ValueError("Referenced case is missing or did not pass the audit")
                if record["image_sha256"] != record["case_id"]:
                    raise ValueError("Run image digest differs from the referenced case")
                prompt = folder / "prompt.txt"
                matches(prompt, record["prompt_sha256"])
                request = read(folder / "request.json")
                if request["prompt"] != prompt.read_bytes().decode("utf-8"):
                    raise ValueError("Request prompt differs from the saved prompt")
                if request["image_sha256"] != record["image_sha256"]:
                    raise ValueError("Request image digest differs from the run")
                images = [folder / name for name in ("input.png", "input.jpg", "input.webp")
                          if (folder / name).is_file()]
                if len(images) != 1:
                    raise ValueError("Expected one preserved run image")
                matches(images[0], record["image_sha256"])
                if status == "running":
                    issue(path, "Unfinished record: may be active or interrupted; inspect before a new attempt")
                elif status in ("succeeded", "failed"):
                    for name in ("stdout.bin", "stderr.bin"):
                        if not (folder / name).is_file():
                            raise ValueError(f"Missing captured evidence: {name}")
                    if not record.get("finished_at"):
                        raise ValueError("Finished status has no finish time")
                    if status == "succeeded":
                        response = json.loads((folder / "response.json").read_text(encoding="utf-8"))
                        if not isinstance(response, dict) or not isinstance(response.get("text"), str):
                            raise ValueError("Successful run has no valid text response")
                        if not response["text"].strip():
                            raise ValueError("Successful run has an empty answer; inspect raw provider output")
                        if not (folder / "interpretation.txt").is_file():
                            raise ValueError("Successful run has no interpretation artifact")
                else:
                    raise ValueError("Unrecognized run status")
            except (OSError, ValueError, KeyError, TypeError) as error:
                issue(path, str(error))

    for path in sorted((root / "reviews").glob("*.json")):
        report["counts"]["reviews"] += 1
        try:
            record = read(path)
            if record["review_id"] != path.stem:
                raise ValueError("Review identity differs from its filename")
            if record["run_id"] not in runs:
                raise ValueError("Review references a missing or unreadable run")
        except (OSError, ValueError, KeyError, TypeError) as error:
            issue(path, str(error))
    audit_research(root, report)
    return report


def audit_research(root, report):
    """Audit new record families as well as legacy image runs, without rewriting."""
    manifests = {"inventories": "inventory.json", "bundles": "bundle.json", "attempts": "attempt.json",
                 "experiments": "experiment.json", "captures": "capture.json"}
    for kind, manifest in manifests.items():
        parent = root / kind
        if not parent.exists():
            continue
        report["counts"][kind] = 0
        for folder in sorted(parent.glob("*")):
            if not folder.is_dir():
                continue
            report["counts"][kind] += 1
            path = folder / manifest
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(value, dict) or value.get("schema_version") != 1:
                    raise ValueError("Unsupported record schema")
                identity = {"inventories": "inventory_id", "bundles": "bundle_id", "attempts": "attempt_id",
                            "experiments": "experiment_id", "captures": "capture_id"}[kind]
                if not re.fullmatch(r"[a-f0-9]{32}", folder.name) or value.get(identity) != folder.name:
                    raise ValueError("Record identity differs from directory")
                allowed = {"inventories": ("completed", "failed"), "bundles": ("prepared", "failed"),
                           "attempts": ("succeeded", "failed"), "experiments": ("completed", "failed"),
                           "captures": ("captured", "failed")}[kind]
                if value.get("status") in ("running", "preparing"):
                    raise ValueError("Unfinished record: may be active or interrupted")
                if value.get("status") not in allowed:
                    raise ValueError("Unrecognized record status")
                if value.get("status") == "failed":
                    if not value.get("error") and kind != "experiments":
                        raise ValueError("Failed record has no error evidence")
                    if kind not in ("attempts", "captures", "experiments"):
                        continue
                if kind == "bundles":
                    verified_bundle(root, folder.name)
                elif kind == "attempts":
                    if value["attempt_id"] != folder.name:
                        raise ValueError("Attempt identity differs from directory")
                    prompt = (folder / "prompt.txt").read_bytes()
                    if hashlib.sha256(prompt).hexdigest() != value["prompt_sha256"]:
                        raise ValueError("Attempt prompt digest mismatch")
                    request = json.loads((folder / "request.json").read_text(encoding="utf-8"))
                    if request["prompt"] != prompt.decode("utf-8"):
                        raise ValueError("Attempt request differs from saved prompt")
                    if request["bundle_sha256"] != value["bundle_sha256"]:
                        raise ValueError("Attempt request bundle differs from manifest")
                    if len(request["inputs"]) != len(value["inputs"]):
                        raise ValueError("Attempt request input count differs from manifest")
                    for item, requested in zip(value["inputs"], request["inputs"]):
                        if requested["sha256"] != item["sha256"] or requested["kind"] != item["kind"]:
                            raise ValueError("Attempt request input differs from manifest")
                        if hashlib.sha256(safe_source(folder, item["file"]).read_bytes()).hexdigest() != item["sha256"]:
                            raise ValueError("Attempt input digest mismatch")
                    for name in ("stdout.bin", "stderr.bin"):
                        if not (folder / name).is_file():
                            raise ValueError(f"Missing captured attempt evidence: {name}")
                    if value["status"] == "succeeded":
                        response = json.loads((folder / "response.json").read_text(encoding="utf-8"))
                        if not isinstance(response.get("text"), str) or not response["text"].strip():
                            raise ValueError("Successful attempt has no nonempty answer")
                        if not (folder / "interpretation.txt").is_file():
                            raise ValueError("Successful attempt has no interpretation")
                elif kind == "captures":
                    data = safe_source(folder, value["data_file"]).read_bytes()
                    if hashlib.sha256(data).hexdigest() != value["sha256"]:
                        raise ValueError("API capture digest mismatch")
                elif kind == "experiments":
                    for entry in value["attempts"]:
                        attempt = json.loads(safe_source(root, "attempts/" + entry["attempt_id"] + "/attempt.json").read_text(encoding="utf-8"))
                        if entry["status"] != attempt["status"]:
                            raise ValueError("Experiment status differs from its attempt evidence")
            except (OSError, ValueError, KeyError, TypeError) as error:
                report["issues"].append({"path": str(path.relative_to(root)), "message": str(error)})
    if (root / "attempt_reviews").exists():
        report["counts"]["attempt_reviews"] = 0
        for path in sorted((root / "attempt_reviews").glob("*.json")):
            report["counts"]["attempt_reviews"] += 1
            try:
                value = json.loads(path.read_text(encoding="utf-8"))
                if value.get("schema_version") != 1 or value["review_id"] != path.stem:
                    raise ValueError("Invalid attempt review identity/schema")
                safe_source(root, "attempts/" + value["attempt_id"] + "/attempt.json").read_bytes()
            except (OSError, ValueError, KeyError, TypeError) as error:
                report["issues"].append({"path": str(path.relative_to(root)), "message": str(error)})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--store", type=Path, default=Path(".chart-punter"))
    report = audit_store(parser.parse_args().store)
    print(json.dumps(report, indent=2))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
