"""Bridge a chosen vision chat-completions endpoint to the local adapter protocol.

Image content format: https://docs.vllm.ai/en/latest/features/multimodal_inputs/
Credentials come only from CHART_PUNTER_API_KEY. No live calls occur on import.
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


def build_request(request, model, *, temperature=0.0, max_tokens=1024, reasoning_effort=None):
    data = Path(request["image_path"]).read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        raise ValueError("Expected a PNG, JPEG, or WebP image signature")
    body = {"model": model, "temperature": temperature, "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": request["prompt"]},
                {"type": "image_url", "image_url": {
                    "url": f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"}},
            ]}]}
    if reasoning_effort is not None:
        body["reasoning_effort"] = reasoning_effort
    return body


def call_endpoint(request, endpoint, model, *, temperature=0.0, max_tokens=1024, timeout=90,
                  reasoning_effort=None):
    parsed = urllib.parse.urlsplit(endpoint)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Endpoint must be a complete HTTP or HTTPS URL")
    if parsed.username or parsed.password:
        raise ValueError("Supply credentials in CHART_PUNTER_API_KEY, not the URL")
    body = build_request(request, model, temperature=temperature, max_tokens=max_tokens,
                         reasoning_effort=reasoning_effort)
    headers = {"Content-Type": "application/json"}
    key = os.environ.get("CHART_PUNTER_API_KEY")
    if key:
        headers["Authorization"] = f"Bearer {key}"
    http_request = urllib.request.Request(
        endpoint, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(http_request, timeout=timeout) as response:
            raw_bytes = response.read()
    except urllib.error.HTTPError as error:
        # Captured by the engine as failed-run stdout. Keep the provider body verbatim.
        sys.stdout.buffer.write(error.read())
        raise ValueError(f"Endpoint returned HTTP {error.code}") from None
    try:
        raw = raw_bytes.decode("utf-8")
        provider = json.loads(raw)
        choice = provider["choices"][0]
        text = choice["message"]["content"]
        finish_reason = choice.get("finish_reason")
        if finish_reason not in (None, "stop"):
            raise ValueError(f"Response did not finish normally: {finish_reason}")
        if isinstance(text, list):
            text = "\n".join(item["text"] for item in text
                             if isinstance(item, dict) and isinstance(item.get("text"), str))
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Provider response did not contain nonempty message text")
    except (ValueError, KeyError, IndexError, TypeError) as error:
        sys.stdout.buffer.write(raw_bytes)
        raise ValueError(f"Provider returned an invalid chat-completions response: {error}") from error
    return {"text": text, "metadata": {
        "adapter": "chat_completions", "endpoint": endpoint,
        "model": provider.get("model", model), "requested_model": model,
        "temperature": temperature, "max_tokens": max_tokens,
        "reasoning_effort": reasoning_effort, "finish_reason": finish_reason,
    }, "raw_response": raw}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True, help="Exact chat-completions URL")
    parser.add_argument("--model", required=True)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--reasoning-effort", help="Optional provider-supported effort; omitted by default")
    args = parser.parse_args()
    try:
        result = call_endpoint(json.load(sys.stdin), args.endpoint, args.model,
                               temperature=args.temperature, max_tokens=args.max_tokens,
                               timeout=args.timeout, reasoning_effort=args.reasoning_effort)
        json.dump(result, sys.stdout, ensure_ascii=False)
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        print(f"Adapter error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
