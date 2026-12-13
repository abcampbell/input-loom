"""Local Ollama vision bridge with explicit native thinking control.

Protocol: https://docs.ollama.com/api/chat
Credentials, if needed, come only from CHART_PUNTER_API_KEY.
"""

import argparse
import base64
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request


def call_endpoint(request, endpoint, model, *, think=None, temperature=0.0,
                  max_tokens=1024, timeout=90):
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Endpoint must be a complete HTTP or HTTPS URL")
    if parsed.username or parsed.password:
        raise ValueError("Supply credentials in CHART_PUNTER_API_KEY, not the URL")
    body = {"model": model, "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
            "messages": [{"role": "user", "content": request["prompt"],
                          "images": [base64.b64encode(
                              Path(request["image_path"]).read_bytes()).decode("ascii")]}]}
    if think is not None:
        body["think"] = think
    headers = {"Content-Type": "application/json"}
    if key := os.environ.get("CHART_PUNTER_API_KEY"):
        headers["Authorization"] = f"Bearer {key}"
    http_request = urllib.request.Request(
        endpoint, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(http_request, timeout=timeout) as response:
            raw_bytes = response.read()
    except urllib.error.HTTPError as error:
        sys.stdout.buffer.write(error.read())
        raise ValueError(f"Endpoint returned HTTP {error.code}") from None
    try:
        raw = raw_bytes.decode("utf-8")
        provider = json.loads(raw)
        text = provider["message"]["content"]
        if provider.get("done") is not True or provider.get("done_reason") not in (None, "stop"):
            raise ValueError(f"Response did not finish normally: {provider.get('done_reason')}")
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Provider response did not contain nonempty message text")
    except (ValueError, KeyError, TypeError) as error:
        sys.stdout.buffer.write(raw_bytes)
        raise ValueError(f"Provider returned an invalid Ollama response: {error}") from error
    return {"text": text, "metadata": {
        "adapter": "ollama_native", "endpoint": endpoint,
        "model": provider.get("model", model), "requested_model": model,
        "think": think, "temperature": temperature, "max_tokens": max_tokens,
        "done_reason": provider.get("done_reason"),
    }, "raw_response": raw}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://127.0.0.1:11434/api/chat")
    parser.add_argument("--model", required=True)
    parser.add_argument("--think", choices=("true", "false", "default"), default="default")
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--timeout", type=float, default=90)
    args = parser.parse_args()
    try:
        result = call_endpoint(
            json.load(sys.stdin), args.endpoint, args.model,
            think={"true": True, "false": False, "default": None}[args.think],
            temperature=args.temperature, max_tokens=args.max_tokens, timeout=args.timeout)
        json.dump(result, sys.stdout, ensure_ascii=False)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Adapter error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
