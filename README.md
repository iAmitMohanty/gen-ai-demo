# Harbor Line demo

A single chat completion against any OpenAI-compatible endpoint. The script prints input and output token counts, appends them to `usage.jsonl`, and checks that every cited quote actually appears in the source passage.

## Run

```bash
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python.exe demo.py
```

On macOS or Linux, create the environment with `python3 -m venv .venv`, install with `.venv/bin/python -m pip install -r requirements.txt`, copy the env file with `cp .env.example .env`, and run `.venv/bin/python demo.py`.

## Model choice

The client speaks only `POST {AI_BASE_URL}/chat/completions`. No vendor SDK is imported. Set `AI_BASE_URL`, `AI_MODEL`, and `AI_API_KEY` in `.env`.

| Provider | `AI_BASE_URL` | Example `AI_MODEL` |
| --- | --- | --- |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| Groq | `https://api.groq.com/openai/v1` | `llama-3.3-70b-versatile` |
| Together | `https://api.together.xyz/v1` | a chat model id from that account |
| Ollama | `http://localhost:11434/v1` | a model already pulled locally |

The default in `.env.example` is `gpt-4o-mini` because it is inexpensive, returns JSON, and fills a `usage` object. Any chat model that honors `response_format: {"type": "json_object"}` is a valid substitute. The script prints the model id from the response body when the provider includes one.

`temperature` is `0` so repeated runs stay close to the same wording. That does not make the model deterministic.

## Cost

Token counts come from the response. The script reads `usage.prompt_tokens` and `usage.completion_tokens`, and falls back to `input_tokens` and `output_tokens` for gateways that use those names. Each run appends one line to `usage.jsonl`:

```json
{"timestamp": "...", "model": "...", "input_tokens": 0, "output_tokens": 0, "estimated_cost_usd": null}
```

Dollars are estimated only when both price variables are set:

```text
cost = (input_tokens / 1_000_000) * AI_INPUT_USD_PER_MTOK
     + (output_tokens / 1_000_000) * AI_OUTPUT_USD_PER_MTOK
```

Those variables are dollars per million tokens. Look up the current rates for the chosen model and put them in `.env`. The commented numbers in `.env.example` are placeholders, not a price list. If either price is blank, or the provider omits usage, the cost field stays unset and the script still records the token counts it has.

## Hallucination check

The prompt includes one fixed passage about the Harbor Line ferry and asks for the crossing time, the adult fare, and the last departure. The model must return JSON:

```json
{
  "answer": "one or two sentences",
  "claims": [
    {"text": "a single claim", "source_quote": "exact words copied from the source"}
  ]
}
```

After that single call, `check_claims` normalizes whitespace and case and requires each `source_quote` to be a substring of the passage. A claim is unsupported when the quote is empty or does not appear in the source. The script prints each claim as `supported` or `unsupported` and exits with status 1 if any claim fails or the body is not JSON.

This catches invented citations. It does not catch a real quote paired with a misleading paraphrase. Read the printed answer against the passage before treating it as correct.

## Limitations

- One request, no tools, no retrieval, no second model call.
- The model can still misread the passage. The local check only verifies that the attached quote is present.
- Invalid JSON skips the claim check. Token usage is still recorded.
- Providers that reject `response_format` will fail this request. Pick a model that supports JSON object output, or the call will error before a check can run.
- Token totals depend on the provider filling `usage`. They are printed as `not reported` when that object is missing.
- Prices in `.env` go stale. The estimate is only as current as those two numbers.
- `usage.jsonl` is local run history. It is gitignored.
