"""Freeze explicitly selected evidence and record each representation change."""

import csv
from html.parser import HTMLParser
import io
import json
from pathlib import Path
from uuid import uuid4

from .engine import digest, now, read_json, write_json
from .intake import folder_for, safe_source


class StaticText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def normalized(asset, data, max_rows, max_chars):
    recipe = {"source_sha256": asset["sha256"], "kind": asset["kind"], "truncated": False}
    if asset["kind"] == "image":
        recipe["operation"] = "identity"
        suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}[asset["mime_type"]]
        return data, "image", asset["mime_type"], suffix, recipe
    text = data.decode("utf-8-sig")
    if asset["kind"] in ("table", "time_series"):
        reader = csv.reader(io.StringIO(text), delimiter="\t" if Path(asset["path"]).suffix.lower() == ".tsv" else ",")
        columns, rows, total = next(reader, []), [], 0
        for row in reader:
            total += 1
            if len(rows) < max_rows:
                rows.append(row)
        recipe.update(operation="delimited-to-json", total_data_rows=total,
                      selected_data_rows=len(rows), row_limit=max_rows)
        recipe["truncated"] = total > max_rows
        text = json.dumps({"columns": columns, "rows": rows},
                          ensure_ascii=False, allow_nan=False)
    elif asset["kind"] in ("structured", "annotation", "dashboard_spec"):
        if Path(asset["path"]).suffix.lower() in (".jsonl", ".ndjson"):
            rows = text.splitlines()
            text = json.dumps([json.loads(row) for row in rows[:max_rows]], ensure_ascii=False, allow_nan=False)
            recipe.update(total_records=len(rows), selected_records=min(len(rows), max_rows), row_limit=max_rows)
            recipe["truncated"] = len(rows) > max_rows
        else:
            text = json.dumps(json.loads(text), ensure_ascii=False, sort_keys=True, allow_nan=False)
        recipe["operation"] = "canonical-json"
    elif asset["kind"] == "dashboard_export":
        parser = StaticText()
        parser.feed(text)
        text = "\n".join(parser.parts)
        recipe["operation"] = "static-html-text-without-script-or-style"
    else:
        recipe["operation"] = "utf8-text"
    recipe.update(total_characters=len(text), character_limit=max_chars)
    if len(text) > max_chars:
        text = text[:max_chars]
        recipe["truncated"] = True
    if recipe["truncated"]:
        text += "\n[EXPLICITLY TRUNCATED: see this input's preparation recipe.]\n"
    return text.encode("utf-8"), "text", "text/plain", ".txt", recipe


def prepare(store, inventory_id, *, asset_ids=(), limit=3, max_rows=200, max_chars=20000,
            include_annotations=False, allow_reference=False):
    if min(limit, max_rows, max_chars) <= 0:
        raise ValueError("Preparation limits must be positive")
    inventory = read_json(folder_for(store, "inventories", inventory_id) / "inventory.json")
    if inventory.get("schema_version") != 1 or inventory.get("status") != "completed":
        raise ValueError("Inventory is not a supported completed scan")
    candidates = inventory["assets"]
    if asset_ids:
        selected = [next((a for a in candidates if a["asset_id"] == key), None) for key in asset_ids]
        if any(a is None for a in selected):
            raise ValueError("Unknown selected asset ID")
        if len(set(asset_ids)) != len(asset_ids):
            raise ValueError("Duplicate selected asset IDs")
    else:
        selected = [a for a in candidates if a["readiness"] == "ready" and a["role"] == "input"][:limit]
    if not selected:
        raise ValueError("No model-ready inputs found; select assets or add an explicit converter")
    for asset in selected:
        if asset["readiness"] != "ready":
            raise ValueError(f"Asset is not ready for preparation: {asset['path']} ({asset['readiness']})")
        if asset["role"] == "annotation" and not include_annotations:
            raise ValueError("Annotations require --include-annotations and explicit selection")
        if asset["role"] == "feedback_or_reference" and not allow_reference:
            raise ValueError("Feedback/reference inputs require --allow-reference and explicit selection")
    identifier = uuid4().hex
    folder = folder_for(store, "bundles", identifier)
    (folder / "sources").mkdir(parents=True)
    (folder / "inputs").mkdir()
    record = {"schema_version": 1, "bundle_id": identifier, "inventory_id": inventory_id,
              "status": "preparing", "created_at": now(), "inputs": [], "sources": [],
              "selection": "explicit" if asset_ids else "top ready input assets by scout priority",
              "permissions": "not assessed; preparation does not authorize training or publication"}
    write_json(folder / "bundle.json", record)
    try:
        for index, asset in enumerate(selected):
            source = safe_source(inventory["source_root"], asset["path"])
            data = source.read_bytes()
            if digest(data) != asset["sha256"]:
                raise ValueError(f"Source changed since intake: {asset['path']}; make a new inventory")
            source_name = f"sources/{index:03d}-{asset['asset_id']}.bin"
            (folder / source_name).write_bytes(data)
            record["sources"].append({"asset_id": asset["asset_id"], "original_path": asset["path"],
                                       "file": source_name, "sha256": asset["sha256"], "role": asset["role"]})
            value, kind, mime, suffix, recipe = normalized(asset, data, max_rows, max_chars)
            name = f"inputs/{index:03d}-{asset['asset_id']}{suffix}"
            (folder / name).write_bytes(value)
            record["inputs"].append({"file": name, "kind": kind, "mime_type": mime,
                                      "sha256": digest(value), "source_asset_id": asset["asset_id"],
                                      "source_path": asset["path"], "recipe": recipe})
        record.update(status="prepared", finished_at=now())
        record["bundle_sha256"] = digest(json.dumps(record["inputs"], sort_keys=True).encode())
    except (OSError, ValueError, UnicodeError, csv.Error) as error:
        record.update(status="failed", error=str(error), finished_at=now())
    write_json(folder / "bundle.json", record, replace=True)
    return record


def verified_bundle(store, identifier):
    folder = folder_for(store, "bundles", identifier)
    record = read_json(folder / "bundle.json")
    if record.get("schema_version") != 1 or record.get("status") != "prepared":
        raise ValueError("Expected a supported prepared bundle")
    if digest(json.dumps(record["inputs"], sort_keys=True).encode()) != record["bundle_sha256"]:
        raise ValueError("Bundle manifest changed after preparation")
    for item in record["inputs"] + record["sources"]:
        path = safe_source(folder, item["file"])
        if digest(path.read_bytes()) != item["sha256"]:
            raise ValueError(f"Bundle evidence changed: {item['file']}")
    return folder, record
