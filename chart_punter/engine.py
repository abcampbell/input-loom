"""The local engineering loop. Model semantics belong in adapters and reviews."""

from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
from datetime import datetime, timezone
from uuid import uuid4


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: dict, *, replace: bool = False) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if replace:
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    else:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)


def image_type(data: bytes) -> tuple[str, str]:
    """Recognize supported image signatures; decoding is the adapter's job."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", ".jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp", ".webp"
    raise ValueError("Expected a PNG, JPEG, or WebP image signature")


class Store:
    def __init__(self, root: str | Path = ".chart-punter"):
        self.root = Path(root).resolve()

    def _record_dir(self, kind: str, identifier: str) -> Path:
        pattern = r"[a-f0-9]{64}" if kind == "cases" else r"[a-f0-9]{32}"
        if not re.fullmatch(pattern, identifier):
            raise ValueError(f"Invalid {kind} identifier")
        return self.root / kind / identifier

    def add(self, image: str | Path, context: dict | None = None) -> dict:
        source = Path(image)
        data = source.read_bytes()
        mime, suffix = image_type(data)
        if context is not None and not isinstance(context, dict):
            raise ValueError("Context must be a JSON object")
        try:
            json.dumps(context, allow_nan=False)
        except (TypeError, ValueError) as error:
            raise ValueError(f"Context must contain valid JSON values: {error}") from error
        case_id = digest(data)
        folder = self._record_dir("cases", case_id)
        if folder.exists():
            case = read_json(folder / "case.json")
            self._verified_image(case)
            if context and context != case["context"]:
                raise ValueError("Image already exists with different context; existing context was preserved")
            return case
        folder.mkdir(parents=True)
        (folder / ("original" + suffix)).write_bytes(data)
        case = {
            "schema_version": 1, "case_id": case_id, "image_sha256": case_id,
            "image_file": "original" + suffix, "mime_type": mime,
            "source_name": source.name, "created_at": now(), "context": context or {},
        }
        write_json(folder / "case.json", case)
        return case

    def _verified_image(self, case: dict) -> Path:
        folder = self._record_dir("cases", case["case_id"])
        image = folder / case["image_file"]
        if image.parent != folder or digest(image.read_bytes()) != case["image_sha256"]:
            raise ValueError("Stored image no longer matches its recorded digest")
        return image

    def run(self, case_id: str, prompt_file: str | Path, command: list[str],
            *, label: str = "", timeout: float = 120) -> dict:
        if not command:
            raise ValueError("An adapter command is required after --")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Timeout must be a positive finite number")
        case = read_json(self._record_dir("cases", case_id) / "case.json")
        image = self._verified_image(case)
        prompt_bytes = Path(prompt_file).read_bytes()
        prompt = prompt_bytes.decode("utf-8")
        run_id = uuid4().hex
        folder = self._record_dir("runs", run_id)
        folder.mkdir(parents=True)
        run_image = folder / ("input" + image.suffix)
        run_image.write_bytes(image.read_bytes())
        request = {"schema_version": 1, "image_path": str(run_image),
                   "image_sha256": case["image_sha256"], "prompt": prompt}
        record = {
            "schema_version": 1, "run_id": run_id, "case_id": case_id,
            "image_sha256": case["image_sha256"], "prompt_sha256": digest(prompt_bytes),
            "label": label, "command": command, "cwd": str(Path.cwd()),
            "python": sys.version, "timeout_seconds": timeout,
            "started_at": now(), "status": "running",
        }
        (folder / "prompt.txt").write_bytes(prompt_bytes)
        write_json(folder / "request.json", request)
        write_json(folder / "run.json", record)
        stdout, stderr = b"", b""
        try:
            completed = subprocess.run(
                command, input=json.dumps(request, ensure_ascii=False).encode("utf-8"),
                capture_output=True, timeout=timeout, shell=False,
                env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            )
            stdout, stderr = completed.stdout, completed.stderr
            record["returncode"] = completed.returncode
            if completed.returncode:
                raise ValueError(f"Adapter exited with code {completed.returncode}")
            result = json.loads(stdout.decode("utf-8"))
            if not isinstance(result, dict) or not isinstance(result.get("text"), str):
                raise ValueError("Adapter must return a JSON object containing string text")
            if "metadata" in result and not isinstance(result["metadata"], dict):
                raise ValueError("Adapter metadata must be a JSON object")
            self._verified_image(case)
            if digest(run_image.read_bytes()) != case["image_sha256"]:
                raise ValueError("Adapter changed its run image; original image was preserved")
            write_json(folder / "response.json", result)
            (folder / "interpretation.txt").write_text(result["text"], encoding="utf-8")
            record["status"] = "succeeded"
        except subprocess.TimeoutExpired as error:
            stdout, stderr = error.stdout or b"", error.stderr or b""
            record.update(status="failed", error="Adapter timed out", error_kind="timeout")
        except KeyboardInterrupt:
            record.update(status="failed", error="Adapter interrupted", error_kind="interrupted")
        except (OSError, ValueError, UnicodeError) as error:
            record.update(status="failed", error=str(error), error_kind=type(error).__name__)
        finally:
            try:
                self._verified_image(case)
                if digest(run_image.read_bytes()) != case["image_sha256"]:
                    raise ValueError("Adapter changed its run image; original image was preserved")
            except (OSError, ValueError) as error:
                record.update(status="failed", error=str(error), error_kind="input_integrity")
            (folder / "stdout.bin").write_bytes(stdout)
            (folder / "stderr.bin").write_bytes(stderr)
            record["finished_at"] = now()
            write_json(folder / "run.json", record, replace=True)
        return record

    def review(self, run_id: str, *, author: str, comment: str, decision: str = "") -> dict:
        read_json(self._record_dir("runs", run_id) / "run.json")
        if not author.strip() or not comment.strip():
            raise ValueError("A review needs an author and comment")
        review_id = uuid4().hex
        folder = self.root / "reviews"
        folder.mkdir(parents=True, exist_ok=True)
        record = {"schema_version": 1, "review_id": review_id, "run_id": run_id,
                  "author": author, "comment": comment, "decision": decision,
                  "created_at": now()}
        write_json(folder / f"{review_id}.json", record)
        return record

    def compare(self, left: str, right: str) -> str:
        records = [read_json(self._record_dir("runs", item) / "run.json")
                   for item in (left, right)]
        if records[0]["image_sha256"] != records[1]["image_sha256"]:
            raise ValueError("Comparison requires the same original image")
        lines = ["# Chart run comparison", "", f"Image: {records[0]['image_sha256']}", "",
                 "This report presents outputs and reviews; it does not score accuracy.", ""]
        review_files = sorted((self.root / "reviews").glob("*.json"))
        reviews = [read_json(path) for path in review_files]
        for record in records:
            folder = self._record_dir("runs", record["run_id"])
            lines.extend([f"## {record['label'] or record['run_id']}", "",
                          f"Run: {record['run_id']}", f"Status: {record['status']}",
                          f"Started: {record['started_at']}",
                          "Adapter command: " + json.dumps(record["command"], ensure_ascii=False),
                          f"Prompt SHA256: {record['prompt_sha256']}", "", "### Prompt", "",
                          (folder / "prompt.txt").read_bytes().decode("utf-8"), "",
                          "### Interpretation", ""])
            if record["status"] == "succeeded":
                response = read_json(folder / "response.json")
                lines.extend(["Adapter metadata: " + json.dumps(response.get("metadata", {}),
                                                               ensure_ascii=False), ""])
                lines.append((folder / "interpretation.txt").read_text(encoding="utf-8"))
            else:
                lines.append(record.get("error", "Run did not finish"))
            lines.extend(["", "### Human reviews", ""])
            matched = sorted((r for r in reviews if r["run_id"] == record["run_id"]),
                             key=lambda r: (r["created_at"], r["review_id"]))
            for review in matched:
                lines.extend([f"{review['author']} ({review['created_at']}): {review['comment']}",
                              f"Decision: {review['decision'] or 'unspecified'}", ""])
            if not matched:
                lines.extend(["No reviews yet.", ""])
        return "\n".join(lines)
