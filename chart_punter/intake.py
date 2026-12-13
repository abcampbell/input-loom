"""Bounded, read-only data scout. Repository contents are data, never commands."""

from __future__ import annotations

from collections import Counter
import csv
import fnmatch
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import urllib.parse
from uuid import uuid4

from .engine import digest, image_type, now, read_json, write_json


SKIP_DIRS = {".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__",
             ".chart-punter", ".research", ".pytest_cache"}
SECRET_NAMES = (".env*", "*.pem", "*.key", "*.p12", "*.pfx", ".git-credentials", ".netrc",
                "credentials*", "*secrets*", "id_rsa*")
FEEDBACK = re.compile(r"(^|[/_.-])(reviews?|labels?|answers?|reference|outcomes?|predictions?)([/_.-]|$)", re.I)
SENSITIVE = re.compile(r'''(?i)["']?(?:api[_-]?key|access[_-]?token|password|authorization)["']?\s*[:=]\s*["']?[^\s"',}]{6,}''')


def linked(path):
    try:
        return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0)
                                         & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))
    except OSError:
        return True


def folder_for(store, kind, identifier):
    if not re.fullmatch(r"[a-f0-9]{32}", identifier):
        raise ValueError(f"Invalid {kind} identifier")
    return Path(store).resolve() / kind / identifier


def safe_source(root, relative):
    root = Path(root).resolve()
    path = root / relative
    if Path(relative).is_absolute() or not path.resolve().is_relative_to(root):
        raise ValueError("Source path escapes its repository")
    current = path
    while current != root:
        if linked(current):
            raise ValueError("Linked source paths are not followed")
        current = current.parent
    return path


def source_root(pointer, destination):
    """HTTPS Git URLs or local directories. No repository scripts or submodules."""
    if pointer.startswith(("https://", "http://")):
        url = urllib.parse.urlsplit(pointer)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Use an HTTPS Git URL without embedded credentials, query, or fragment")
        if not shutil.which("git"):
            raise ValueError("Git is required for HTTPS repository pointers; local directories work without it")
        checkout = destination / "checkout"
        hooks = destination / "empty-hooks"
        hooks.mkdir()
        result = subprocess.run(
            ["git", "-c", f"core.hooksPath={hooks}", "-c", "core.symlinks=false",
             "clone", "--depth", "1", "--no-recurse-submodules", "--", pointer, str(checkout)],
            capture_output=True, timeout=120, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
        (destination / "clone.stdout.bin").write_bytes(result.stdout)
        (destination / "clone.stderr.bin").write_bytes(result.stderr)
        if result.returncode:
            raise ValueError("Git clone failed; inspect clone.stderr.bin in the inventory directory")
        root = checkout
    else:
        root = Path(pointer).expanduser().resolve()
        if not root.is_dir():
            raise ValueError("Source must be a local directory or an HTTPS Git repository URL")
    commit = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True) if shutil.which("git") else None
    return root, commit.stdout.decode().strip() if commit and commit.returncode == 0 else None


def classify(relative, data):
    suffix = Path(relative).suffix.lower()
    result = {"kind": "other", "readiness": "unsupported", "priority": 9,
              "confidence": "low", "reason": "No built-in conversion for this format",
              "recommended_input": "custom converter", "role": "input"}
    try:
        mime, _ = image_type(data)
        result.update(kind="image", mime_type=mime, readiness="ready", priority=1,
                      confidence="high", reason="Supported raster image signature",
                      recommended_input="unchanged image bytes + question")
    except ValueError:
        if suffix in (".csv", ".tsv"):
            text = data.decode("utf-8-sig")
            reader = csv.reader(io.StringIO(text), delimiter="\t" if suffix == ".tsv" else ",")
            header = next(reader, [])
            result.update(kind="table", readiness="ready", priority=2, confidence="high",
                          columns=header[:100], reason="Delimited table; explicit row cap during preparation",
                          recommended_input="canonical rows with original column names")
            lowered = {x.lower() for x in header}
            if lowered & {"date", "time", "timestamp"} and lowered & {"price", "close", "value", "open"}:
                result.update(kind="time_series", confidence="medium",
                              reason="Column names suggest a time series; semantics need inspection")
        elif suffix in (".json", ".jsonl", ".ndjson"):
            text = data.decode("utf-8-sig")
            sample = json.loads(text.splitlines()[0]) if suffix != ".json" else json.loads(text)
            keys = list(sample) if isinstance(sample, dict) else []
            result.update(kind="structured", readiness="ready", priority=2, confidence="high",
                          keys=keys[:100], reason="Structured local data snapshot",
                          recommended_input="canonical JSON text; preserve field names and units")
            if set(keys) & {"openapi", "swagger"}:
                result.update(kind="api_spec", readiness="capture_required", priority=5,
                              reason="API description, not captured observations",
                              recommended_input="explicit capture-api call; do not fetch discovered endpoints automatically")
            elif "profiles" in keys and "schema_version" in keys:
                result.update(kind="model_configuration", readiness="context_only", priority=7,
                              reason="Model matrix/configuration, not observations to interpret",
                              recommended_input="configure experiment runners; do not treat as research data")
            elif "rights" in keys and "source" in keys:
                result.update(kind="provenance", readiness="context_only", priority=7,
                              reason="Provenance/permission sidecar; keep separate from the task inputs",
                              recommended_input="retain as intake context, not as implicit model input")
            elif "capture_id" in keys and "http_status" in keys:
                result.update(kind="capture_metadata", readiness="context_only", priority=7,
                              reason="API capture provenance; use its response file for observations",
                              recommended_input="retain as provenance alongside the captured response")
            elif set(keys) & {"traces", "panels", "layout", "dashboard"}:
                result.update(kind="dashboard_spec", confidence="medium",
                              reason="Dashboard/plot specification; may contain data and layout",
                              recommended_input="JSON text now; add an explicit rendered screenshot when needed")
            elif set(keys) & {"points", "polylines", "shapes", "annotations"}:
                result.update(kind="annotation", priority=4, confidence="medium", role="annotation",
                              reason="Possible line/point annotations; select deliberately alongside the image",
                              recommended_input="explicit annotation JSON + its referenced image")
        elif suffix in (".html", ".htm"):
            result.update(kind="dashboard_export", readiness="ready", priority=3, confidence="medium",
                          reason="Static HTML text can be extracted; JavaScript charts will not be rendered",
                          recommended_input="static text extraction; screenshot required for rendered geometry")
        elif suffix == ".svg":
            result.update(kind="vector_chart", readiness="ready", priority=3, confidence="medium",
                          reason="SVG geometry is available as text, not raster vision input",
                          recommended_input="explicit SVG text, or a separately recorded raster conversion")
        elif suffix in (".txt", ".md"):
            result.update(kind="text", readiness="ready", priority=4, confidence="high",
                          reason="UTF-8 text; relevance is unknown until the task is specified",
                          recommended_input="bounded UTF-8 excerpt with truncation recorded")
        elif suffix == ".pdf":
            result.update(kind="document", readiness="conversion_required", priority=5,
                          confidence="high", reason="PDF needs an explicit page/text extraction adapter",
                          recommended_input="derived page image/text with page identity and source hash")
    if FEEDBACK.search(relative):
        result.update(role="feedback_or_reference", priority=8,
                      reason="Filename suggests labels, feedback, reference values, or outcomes; excluded from automatic selection")
    if suffix in (".json", ".jsonl", ".ndjson", ".csv", ".tsv", ".txt", ".md", ".html", ".svg"):
        text = data.decode("utf-8-sig", errors="replace")
        if SENSITIVE.search(text):
            result.update(readiness="sensitive", priority=10, confidence="medium",
                          reason="Possible credential content; not eligible for preparation")
    return result


def scout(store, pointer, *, max_files=2000, max_bytes=20_000_000, excludes=()):
    if max_files <= 0 or max_bytes <= 0:
        raise ValueError("Scan limits must be positive")
    identifier = uuid4().hex
    folder = folder_for(store, "inventories", identifier)
    folder.mkdir(parents=True)
    record = {"schema_version": 1, "inventory_id": identifier, "created_at": now(),
              "source": pointer, "status": "running", "assets": [], "skipped": [],
              "limits": {"max_files": max_files, "max_bytes_per_file": max_bytes}, "truncated": False,
              "permissions": "not assessed; file format detection does not establish rights"}
    write_json(folder / "inventory.json", record)
    try:
        root, commit = source_root(pointer, folder)
        record.update(source_root=str(root), git_commit=commit)
        store_root = Path(store).resolve()
        candidates = []
        for parent, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS
                             and not linked(Path(parent) / d)
                             and not (Path(parent) / d).resolve().is_relative_to(store_root))
            for name in sorted(files):
                relative = (Path(parent) / name).relative_to(root).as_posix()
                if any(fnmatch.fnmatch(name.lower(), x) for x in SECRET_NAMES):
                    record["skipped"].append({"path": relative, "reason": "credential-like filename"})
                    continue
                if any(fnmatch.fnmatch(relative, x) for x in excludes):
                    continue
                candidates.append(relative)
                if len(candidates) >= max_files:
                    record["truncated"] = True
                    break
            if record["truncated"]:
                break
        ignored = set()
        if (root / ".git").exists():
            if not shutil.which("git"):
                raise ValueError("Git is required to honor this repository's ignore rules")
            check = subprocess.run(["git", "-C", str(root), "check-ignore", "--stdin", "-z"],
                                   input=b"\0".join(x.encode() for x in candidates), capture_output=True)
            if check.returncode not in (0, 1):
                raise ValueError("Could not apply repository ignore rules")
            ignored = set(check.stdout.decode().strip("\0").split("\0"))
        for relative in candidates:
            if relative in ignored:
                continue
            try:
                path = safe_source(root, relative)
                if not path.is_file() or path.stat().st_size > max_bytes:
                    record["skipped"].append({"path": relative, "reason": "not regular or over size limit"})
                    continue
                with path.open("rb") as handle:
                    data = handle.read(max_bytes + 1)
                if len(data) > max_bytes:
                    raise ValueError("File grew beyond the scan size limit")
                info = classify(relative, data)
                record["assets"].append({"asset_id": digest(relative.encode())[:16], "path": relative,
                                         "sha256": digest(data), "bytes": len(data), **info})
            except (OSError, ValueError, UnicodeError, csv.Error, RecursionError) as error:
                record["skipped"].append({"path": relative, "reason": str(error)})
        record["assets"].sort(key=lambda a: (a["priority"], a["path"]))
        record.update(status="completed", finished_at=now(),
                      counts=dict(Counter(a["kind"] for a in record["assets"])))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        record.update(status="failed", error=str(error), finished_at=now())
    write_json(folder / "inventory.json", record, replace=True)
    lines = ["# Data scout", "", f"Inventory: {identifier}", f"Status: {record['status']}",
             "", "Priorities are format/readiness heuristics, not judgments of scientific value or permission.",
             "No source scripts were run; discovered APIs were not fetched.", ""]
    for asset in record["assets"]:
        lines += [f"- `{asset['asset_id']}` `{asset['path']}`: {asset['kind']}, "
                  f"{asset['readiness']}, confidence {asset['confidence']}. {asset['reason']}",
                  f"  Suggested model input: {asset['recommended_input']}."]
    if record["truncated"]:
        lines += ["", "Scan stopped at its configured file limit; this is not a complete inventory."]
    if record.get("error"):
        lines += ["", record["error"]]
    (folder / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return record
