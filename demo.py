"""One-call, vendor-neutral demo.

Sends a single OpenAI-compatible chat completion, records token usage,
and checks each cited quote against the source passage locally.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent
USAGE_LOG = ROOT / "usage.jsonl"

SOURCE = (
    "The Harbor Line ferry runs between Pier 4 and Gull Island. "
    "The first departure is 06:40 and the last is 21:10. "
    "A one-way adult fare is 9 dollars. Bicycles ride free. "
    "The crossing takes 22 minutes in calm weather. "
    "Service is suspended when sustained winds exceed 35 knots."
)

QUESTION = "How long is the crossing, what is the adult fare, and when is the last boat?"

SYSTEM_PROMPT = (
    "Answer only from the source passage. Do not add facts that are not in it. "
    'Return a JSON object with keys "answer" and "claims". '
    '"answer" is one or two sentences. '
    '"claims" is an array of objects, each with "text" (one claim) and '
    '"source_quote" (words copied exactly from the source that support that claim). '
    "If the source does not support a claim, omit that claim."
)


def normalize(text: str) -> str:
    return " ".join(text.lower().split())


def check_claims(data: dict) -> list[tuple[str, str, bool]]:
    """Mark a claim supported only when its quote appears in the source."""
    source = normalize(SOURCE)
    results: list[tuple[str, str, bool]] = []
    claims = data.get("claims") or []
    if not isinstance(claims, list):
        return results
    for claim in claims:
        if not isinstance(claim, dict):
            results.append((str(claim), "", False))
            continue
        text = str(claim.get("text", "")).strip()
        quote = str(claim.get("source_quote", "")).strip()
        supported = bool(normalize(quote)) and normalize(quote) in source
        results.append((text, quote, supported))
    return results


def load_dotenv(path: Path) -> None:
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        print(f"Missing {name}. Copy .env.example to .env and fill it in.", file=sys.stderr)
        raise SystemExit(1)
    return value


def token_counts(usage: dict) -> tuple[int | None, int | None]:
    if not isinstance(usage, dict):
        return None, None
    input_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    output_tokens = usage.get("completion_tokens", usage.get("output_tokens"))
    return _as_int(input_tokens), _as_int(output_tokens)


def _as_int(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def price_per_million(name: str) -> float | None:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        price = float(raw)
    except ValueError:
        print(f"{name} is not a number; skipping cost.", file=sys.stderr)
        return None
    if price < 0:
        print(f"{name} is negative; skipping cost.", file=sys.stderr)
        return None
    return price


def estimate_cost(input_tokens: int | None, output_tokens: int | None) -> float | None:
    if input_tokens is None or output_tokens is None:
        return None
    input_price = price_per_million("AI_INPUT_USD_PER_MTOK")
    output_price = price_per_million("AI_OUTPUT_USD_PER_MTOK")
    if input_price is None or output_price is None:
        return None
    return (input_tokens / 1_000_000) * input_price + (output_tokens / 1_000_000) * output_price


def message_text(body: dict) -> str:
    choices = body.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return ""
    message = choices[0].get("message") or {}
    content = message.get("content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return ""


def record_usage(
    model: str,
    input_tokens: int | None,
    output_tokens: int | None,
    cost: float | None,
) -> None:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "estimated_cost_usd": cost,
    }
    with USAGE_LOG.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry) + "\n")


def main() -> None:
    load_dotenv(ROOT / ".env")
    base_url = require_env("AI_BASE_URL").rstrip("/")
    model = require_env("AI_MODEL")
    api_key = require_env("AI_API_KEY")

    user_prompt = f"Source:\n{SOURCE}\n\nQuestion: {QUESTION}"
    response = httpx.post(
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        json={
            "model": model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        },
        timeout=60,
    )
    response.raise_for_status()
    body = response.json()

    reported_model = str(body.get("model") or model)
    input_tokens, output_tokens = token_counts(body.get("usage") or {})
    cost = estimate_cost(input_tokens, output_tokens)
    record_usage(reported_model, input_tokens, output_tokens, cost)

    print(f"model: {reported_model}")
    print(f"input_tokens: {input_tokens if input_tokens is not None else 'not reported'}")
    print(f"output_tokens: {output_tokens if output_tokens is not None else 'not reported'}")
    if cost is None:
        print("estimated_cost_usd: not estimated (set AI_INPUT_USD_PER_MTOK and AI_OUTPUT_USD_PER_MTOK)")
    else:
        print(f"estimated_cost_usd: {cost:.8f}")
    print(f"usage_log: {USAGE_LOG}")

    raw = message_text(body)
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        print("hallucination_check: skipped (response was not JSON)")
        print("raw_response:")
        print(raw)
        raise SystemExit(1)

    if not isinstance(data, dict):
        print("hallucination_check: skipped (JSON was not an object)")
        print(raw)
        raise SystemExit(1)

    print(f"answer: {data.get('answer', '')}")
    results = check_claims(data)
    if not results:
        print("hallucination_check: no claims returned")
        return

    unsupported = 0
    for text, quote, supported in results:
        label = "supported" if supported else "unsupported"
        if not supported:
            unsupported += 1
        print(f"[{label}] {text}")
        print(f"  quote: {quote}")
    print(f"hallucination_check: {len(results) - unsupported} supported, {unsupported} unsupported")
    if unsupported:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
