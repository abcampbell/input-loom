"""Run a frozen bundle across explicitly configured models; preserve every attempt."""

import ipaddress
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import urllib.parse
from uuid import uuid4

from .adapter import ENDPOINTS
from .bundles import verified_bundle
from .engine import digest, now, read_json, write_json
from .intake import folder_for


PROFILE_KEYS = {"id", "provider", "model", "endpoint", "enabled", "supports_images", "size_band",
                "parameters_billion", "active_parameters_billion", "quantization", "revision",
                "max_tokens", "timeout_seconds", "think", "reasoning_effort"}


def profiles_from(path):
    value = read_json(Path(path))
    if not isinstance(value, dict) or value.get("schema_version") != 1 or not isinstance(value.get("profiles"), list):
        raise ValueError("Expected a version 1 model matrix with profiles")
    ids = set()
    for profile in value["profiles"]:
        if not isinstance(profile, dict) or set(profile) - PROFILE_KEYS:
            raise ValueError("Unknown model profile fields; credentials belong only in environment variables")
        if not isinstance(profile.get("id"), str) or not profile["id"] or profile["id"] in ids:
            raise ValueError("Model profile IDs must be nonempty and unique")
        ids.add(profile["id"])
        if profile.get("provider") not in (*ENDPOINTS, "fixture"):
            raise ValueError("Unsupported model provider")
        if not isinstance(profile.get("enabled", False), bool):
            raise ValueError("enabled must be boolean")
        if "supports_images" in profile and not isinstance(profile["supports_images"], bool):
            raise ValueError("supports_images must be boolean")
        if profile.get("model") is not None and not isinstance(profile["model"], str):
            raise ValueError("model must be an exact identifier string")
        timeout = profile.get("timeout_seconds", 120)
        if not isinstance(timeout, (int, float)) or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("Profile timeout must be positive and finite")
        if not isinstance(profile.get("max_tokens", 1024), int) or profile.get("max_tokens", 1024) <= 0:
            raise ValueError("Profile token budget must be a positive integer")
        if profile.get("think", "default") not in ("true", "false", "default"):
            raise ValueError("think must be true, false, or default")
        endpoint = profile.get("endpoint")
        if endpoint:
            url = urllib.parse.urlsplit(endpoint)
            if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
                raise ValueError("Model URLs must not contain credentials, query, or fragment")
    return value


def hosted(profile):
    if profile["provider"] in ("openai", "anthropic"):
        return True
    if profile["provider"] == "fixture":
        return False
    host = urllib.parse.urlsplit(profile.get("endpoint") or ENDPOINTS[profile["provider"]]).hostname
    if host == "localhost":
        return False
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return True


def run_one(store, bundle_id, prompt_file, profile, *, allow_hosted=False):
    bundle_folder, bundle = verified_bundle(store, bundle_id)
    prompt_bytes = Path(prompt_file).read_bytes()
    prompt = prompt_bytes.decode("utf-8")
    identifier = uuid4().hex
    folder = folder_for(store, "attempts", identifier)
    (folder / "inputs").mkdir(parents=True)
    inputs = []
    for index, item in enumerate(bundle["inputs"]):
        name = f"inputs/{index:03d}{Path(item['file']).suffix}"
        data = (bundle_folder / item["file"]).read_bytes()
        (folder / name).write_bytes(data)
        inputs.append({**item, "file": name, "path": str(folder / name)})
    request = {"schema_version": 2, "prompt": prompt, "bundle_sha256": bundle["bundle_sha256"],
               "inputs": [{k: item[k] for k in ("path", "kind", "mime_type", "sha256", "source_path")}
                          for item in inputs]}
    timeout = profile.get("timeout_seconds", 120)
    command = [sys.executable, "-m", "chart_punter.adapter", "--provider", profile["provider"],
               "--model", profile.get("model") or "", "--max-tokens", str(profile.get("max_tokens", 1024)),
               "--timeout", str(max(1, timeout - 5)), "--think", profile.get("think", "default")]
    if profile.get("endpoint"):
        command += ["--endpoint", profile["endpoint"]]
    if profile.get("reasoning_effort") is not None:
        command += ["--reasoning-effort", str(profile["reasoning_effort"])]
    record = {"schema_version": 1, "attempt_id": identifier, "bundle_id": bundle_id,
              "bundle_sha256": bundle["bundle_sha256"], "prompt_sha256": digest(prompt_bytes),
              "profile": profile, "command": command, "inputs": inputs,
              "started_at": now(), "status": "running", "python": sys.version,
              "cwd": str(Path.cwd()), "timeout_seconds": timeout}
    (folder / "prompt.txt").write_bytes(prompt_bytes)
    write_json(folder / "request.json", request)
    write_json(folder / "attempt.json", record)
    stdout, stderr = b"", b""
    try:
        if hosted(profile) and not allow_hosted:
            raise ValueError("Hosted/non-loopback processing requires explicit --allow-hosted for this invocation")
        if any(i["kind"] == "image" for i in inputs) and profile.get("supports_images") is not True:
            raise ValueError("Profile does not explicitly declare image support")
        completed = subprocess.run(command, input=json.dumps(request).encode("utf-8"),
                                   capture_output=True, timeout=timeout, shell=False,
                                   env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        stdout, stderr = completed.stdout, completed.stderr
        record["returncode"] = completed.returncode
        if completed.returncode:
            raise ValueError(f"Adapter exited with code {completed.returncode}; inspect stderr.bin and stdout.bin")
        response = json.loads(stdout.decode("utf-8"))
        if not isinstance(response, dict) or not isinstance(response.get("text"), str) or not response["text"].strip():
            raise ValueError("Adapter returned no nonempty text")
        write_json(folder / "response.json", response)
        (folder / "interpretation.txt").write_text(response["text"], encoding="utf-8")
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
            verified_bundle(store, bundle_id)
            for item in inputs:
                if digest(Path(item["path"]).read_bytes()) != item["sha256"]:
                    raise ValueError("Adapter modified a run-specific input")
        except (OSError, ValueError) as error:
            record.update(status="failed", error=str(error), error_kind="input_integrity")
        (folder / "stdout.bin").write_bytes(stdout)
        (folder / "stderr.bin").write_bytes(stderr)
        record["finished_at"] = now()
        write_json(folder / "attempt.json", record, replace=True)
    return record


def experiment(store, bundle_id, prompt, models_file, *, profile_id=None, allow_hosted=False):
    matrix = profiles_from(models_file)
    profiles = [p for p in matrix["profiles"] if p["id"] == profile_id] if profile_id else [
        p for p in matrix["profiles"] if p.get("enabled") is True]
    if not profiles:
        raise ValueError("No matching/enabled model profiles; configure the model matrix")
    identifier = uuid4().hex
    folder = folder_for(store, "experiments", identifier)
    folder.mkdir(parents=True)
    summary = {"schema_version": 1, "experiment_id": identifier, "bundle_id": bundle_id,
               "started_at": now(), "status": "running", "attempts": []}
    write_json(folder / "experiment.json", summary)
    write_json(folder / "models.json", matrix)
    try:
        for profile in profiles:
            result = run_one(store, bundle_id, prompt, profile, allow_hosted=allow_hosted)
            summary["attempts"].append({"attempt_id": result["attempt_id"], "profile_id": profile["id"],
                                         "status": result["status"], "error": result.get("error")})
            write_json(folder / "experiment.json", summary, replace=True)
            if result.get("error_kind") == "interrupted":
                summary["error"] = "Experiment interrupted; remaining profiles were not executed"
                break
        summary["status"] = "completed" if all(a["status"] == "succeeded" for a in summary["attempts"]) else "failed"
    except (OSError, ValueError, KeyboardInterrupt) as error:
        summary.update(status="failed", error=str(error) or "Experiment interrupted")
    summary["finished_at"] = now()
    write_json(folder / "experiment.json", summary, replace=True)
    (folder / "report.md").write_text(experiment_report(store, summary), encoding="utf-8")
    return summary


def experiment_report(store, summary):
    lines = ["# Model experiment", "", f"Experiment: {summary['experiment_id']}",
             f"Bundle: {summary['bundle_id']}", f"Status: {summary['status']}", "",
             "Execution success is not correctness. Outputs are evidence, not benchmark labels or scores.", ""]
    for entry in summary["attempts"]:
        folder = folder_for(store, "attempts", entry["attempt_id"])
        attempt = read_json(folder / "attempt.json")
        lines += [f"## {entry['profile_id']}", "", f"Attempt: {entry['attempt_id']}",
                  f"Status: {entry['status']}", "Profile: " + json.dumps(attempt["profile"]),
                  f"Bundle digest: {attempt['bundle_sha256']}", f"Prompt digest: {attempt['prompt_sha256']}",
                  "", "### Exact prompt", "", (folder / "prompt.txt").read_text(encoding="utf-8"), "",
                  "### Answer or failure", "", (folder / "interpretation.txt").read_text(encoding="utf-8")
                  if entry["status"] == "succeeded" else attempt.get("error", "Unfinished"), ""]
        reviews = [read_json(path) for path in sorted((Path(store) / "attempt_reviews").glob("*.json"))]
        for review in reviews:
            if review["attempt_id"] == entry["attempt_id"]:
                lines += [f"Review by {review['author']} ({review['created_at']}): {review['comment']}",
                          f"Decision: {review['decision'] or 'unspecified'}", ""]
    return "\n".join(lines)


def compare_attempts(store, left, right):
    records = [read_json(folder_for(store, "attempts", key) / "attempt.json") for key in (left, right)]
    if records[0]["bundle_sha256"] != records[1]["bundle_sha256"]:
        raise ValueError("Matched comparison requires identical prepared input bundles")
    summary = {"experiment_id": f"comparison {left} / {right}", "bundle_id": records[0]["bundle_id"],
               "status": "evidence comparison", "attempts": [
                   {"attempt_id": record["attempt_id"], "profile_id": record["profile"]["id"],
                    "status": record["status"]} for record in records]}
    return experiment_report(store, summary)


def review_attempt(store, attempt_id, *, author, comment, decision=""):
    read_json(folder_for(store, "attempts", attempt_id) / "attempt.json")
    if not author.strip() or not comment.strip():
        raise ValueError("A review needs an author and comment")
    identifier = uuid4().hex
    folder = Path(store).resolve() / "attempt_reviews"
    folder.mkdir(parents=True, exist_ok=True)
    record = {"schema_version": 1, "review_id": identifier, "attempt_id": attempt_id,
              "author": author, "comment": comment, "decision": decision, "created_at": now()}
    write_json(folder / f"{identifier}.json", record)
    return record
