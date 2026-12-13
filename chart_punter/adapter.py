"""Provider boundaries for frozen multimodal requests. No fallback or retries."""

import argparse
import base64
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request

from .engine import digest, image_type
from .transport import open_request


ENDPOINTS = {"openai": "https://api.openai.com/v1/responses",
             "anthropic": "https://api.anthropic.com/v1/messages",
             "ollama": "http://127.0.0.1:11434/api/chat",
             "chat": "http://127.0.0.1:8000/v1/chat/completions"}
KEYS = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY",
        "ollama": "CHART_PUNTER_API_KEY", "chat": "CHART_PUNTER_API_KEY"}


def input_parts(request):
    """Only explicitly prepared inputs; no source repo, feedback, or API access."""
    parts = [{"kind": "text", "text": request["prompt"]}]
    inputs = request.get("inputs")
    if inputs is None:
        inputs = [{"kind": "image", "path": request["image_path"],
                   "sha256": request["image_sha256"]}]
    for item in inputs:
        data = Path(item["path"]).read_bytes()
        if digest(data) != item["sha256"]:
            raise ValueError("Input digest differs from the prepared evidence")
        if item["kind"] == "image":
            mime, _ = image_type(data)
            parts.append({"kind": "image", "mime_type": mime,
                          "base64": base64.b64encode(data).decode("ascii")})
        elif item["kind"] == "text":
            name = item.get("source_path", "prepared text")
            parts.append({"kind": "text", "text": f"\nBEGIN INPUT DATA ({name})\n"
                          + data.decode("utf-8") + "\nEND INPUT DATA\n"})
        else:
            raise ValueError(f"Unsupported prepared input kind: {item['kind']}")
    return parts


def build_body(provider, request, model, *, max_tokens=1024, think=None, reasoning_effort=None):
    parts = input_parts(request)
    if provider == "openai":
        content = [{"type": "input_text", "text": p["text"]} if p["kind"] == "text" else
                   {"type": "input_image", "image_url": f"data:{p['mime_type']};base64,{p['base64']}"}
                   for p in parts]
        body = {"model": model, "max_output_tokens": max_tokens, "store": False,
                "input": [{"role": "user", "content": content}]}
        if reasoning_effort is not None:
            body["reasoning"] = {"effort": reasoning_effort}
        return body
    if provider == "anthropic":
        content = [{"type": "text", "text": p["text"]} if p["kind"] == "text" else
                   {"type": "image", "source": {"type": "base64", "media_type": p["mime_type"],
                                                "data": p["base64"]}} for p in parts]
        return {"model": model, "max_tokens": max_tokens,
                "messages": [{"role": "user", "content": content}]}
    if provider == "ollama":
        message = {"role": "user", "content": "\n".join(p["text"] for p in parts if p["kind"] == "text")}
        images = [p["base64"] for p in parts if p["kind"] == "image"]
        if images:
            message["images"] = images
        body = {"model": model, "stream": False, "messages": [message],
                "options": {"temperature": 0, "num_predict": max_tokens}}
        if think is not None:
            body["think"] = think
        return body
    if provider == "chat":
        content = [{"type": "text", "text": p["text"]} if p["kind"] == "text" else
                   {"type": "image_url", "image_url": {
                       "url": f"data:{p['mime_type']};base64,{p['base64']}"}} for p in parts]
        body = {"model": model, "max_tokens": max_tokens, "temperature": 0,
                "messages": [{"role": "user", "content": content}]}
        if reasoning_effort is not None:
            body["reasoning_effort"] = reasoning_effort
        return body
    raise ValueError("Unknown provider")


def response_text(provider, value):
    if not isinstance(value, dict):
        raise ValueError("Provider response must be an object")
    if provider == "openai":
        if value.get("status") != "completed":
            raise ValueError(f"Response is not completed: {value.get('status')}")
        text = "\n".join(part["text"] for output in value.get("output", [])
                         if output.get("type") == "message" for part in output.get("content", [])
                         if part.get("type") == "output_text")
    elif provider == "anthropic":
        if value.get("stop_reason") not in ("end_turn", "stop_sequence"):
            raise ValueError(f"Response did not finish normally: {value.get('stop_reason')}")
        text = "\n".join(p["text"] for p in value.get("content", []) if p.get("type") == "text")
    elif provider == "ollama":
        if value.get("done") is not True or value.get("done_reason") not in (None, "stop"):
            raise ValueError(f"Response did not finish normally: {value.get('done_reason')}")
        text = value["message"]["content"]
    else:
        choice = value["choices"][0]
        if choice.get("finish_reason") not in (None, "stop"):
            raise ValueError(f"Response did not finish normally: {choice.get('finish_reason')}")
        text = choice["message"]["content"]
        if isinstance(text, list):
            text = "\n".join(p["text"] for p in text if p.get("type") == "text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Provider returned no nonempty final text")
    return text


def call(provider, request, model, *, endpoint=None, max_tokens=1024, timeout=90,
         think=None, reasoning_effort=None):
    if provider == "fixture":
        parts = input_parts(request)
        return {"text": f"FIXTURE ONLY: {len(parts) - 1} prepared inputs; no model inference performed.",
                "metadata": {"provider": "fixture", "synthetic": True}}
    if not model or model.startswith("SET_"):
        raise ValueError("Configure an exact model identifier before running this provider")
    endpoint = endpoint or ENDPOINTS[provider]
    url = urllib.parse.urlsplit(endpoint)
    if url.scheme not in ("http", "https") or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Endpoint must be HTTP(S) without embedded credentials, query, or fragment")
    key = os.environ.get(KEYS[provider])
    if provider in ("openai", "anthropic") and not key:
        raise ValueError(f"Set {KEYS[provider]} in the environment")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["x-api-key" if provider == "anthropic" else "Authorization"] = key if provider == "anthropic" else f"Bearer {key}"
    if provider == "anthropic":
        headers["anthropic-version"] = "2023-06-01"
    body = build_body(provider, request, model, max_tokens=max_tokens,
                      think=think, reasoning_effort=reasoning_effort)
    http_request = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"),
                                         headers=headers, method="POST")
    try:
        with open_request(http_request, timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        sys.stdout.buffer.write(error.read())
        raise ValueError(f"Provider HTTP {error.code}; raw body preserved") from None
    try:
        value = json.loads(raw.decode("utf-8"))
        text = response_text(provider, value)
    except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        sys.stdout.buffer.write(raw)
        raise ValueError(f"Invalid/incomplete {provider} response: {error}") from error
    return {"text": text, "metadata": {"provider": provider, "endpoint": endpoint,
            "requested_model": model, "model": value.get("model", model),
            "max_tokens": max_tokens, "think": think, "reasoning_effort": reasoning_effort,
            "usage": value.get("usage"), "adapter_sha256": digest(Path(__file__).read_bytes())},
            "raw_response": raw.decode("utf-8")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, choices=(*ENDPOINTS, "fixture"))
    parser.add_argument("--model", default="")
    parser.add_argument("--endpoint")
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--think", choices=("true", "false", "default"), default="default")
    parser.add_argument("--reasoning-effort")
    args = parser.parse_args()
    try:
        if args.max_tokens <= 0 or args.timeout <= 0:
            raise ValueError("Token and timeout limits must be positive")
        result = call(args.provider, json.load(sys.stdin), args.model, endpoint=args.endpoint,
                      max_tokens=args.max_tokens, timeout=args.timeout,
                      think={"true": True, "false": False, "default": None}[args.think],
                      reasoning_effort=args.reasoning_effort)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Adapter error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
