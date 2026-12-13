# Experiment engineering loop

Build one repeatable action: choose a chart and a question, run one approach, inspect its answer, record feedback, change one thing, and compare. The first implementation makes those attempts inspectable. Our chart vocabulary and technical frameworks will develop from the attempts.

## The working loop

1. Add an image. Preserve the original bytes and give it a stable identity.
2. Write a question in a prompt file. It can ask for description, a particular relationship, a pattern, or another task; the engine does not decide.
3. Run an adapter. It receives the image and exact prompt, calls the chosen approach, and returns text.
4. Inspect the saved answer and record a human review.
5. Change the prompt, model, or method; create a new run on the same image.
6. Compare both answers and reviews. Record the next question.

Start from the runnable walkthrough in README.md. The offline fixture proves that records move through the loop. It does not interpret charts.

The 0.2 [repo-first workbench](repo-workbench.md) extends this loop: `intake` scouts a local folder or HTTPS Git repo, `prepare` freezes explicit image/text representations, `experiment` runs configured models on the same bundle, `review-attempt` appends feedback, and `compare-attempts` requires identical prepared evidence. `advise` can ask a model to prioritize inventory metadata without applying its suggestions. `capture-api` performs only an explicit bounded GET; discovered APIs and dashboard JavaScript are not executed.

Original case/run/review contracts remain version 1. New inventory, bundle, attempt, experiment, capture, and attempt-review records are independent version 1 contracts; bundle adapters receive request version 2 with explicit image/text inputs. The original image adapter request remains supported. Originals and derived representations have separate hashes and recorded conversion recipes. `audit` checks both record families without changing their state. See [the runbook](repo-workbench.md) for exact storage and limits and [the model/training plan](model-and-training-plan.md) for the research ladder. `export-dataset` consumes explicit labels and permission evidence; it does not execute training or promote reviews to labels.

## Small building blocks

| Block | Responsibility | Stable reference |
| --- | --- | --- |
| Case | Preserve an image and optional source context | SHA256 of original image bytes |
| Run | Preserve one question, one adapter execution, and its result or failure | Unique run ID |
| Review | Attach an author's feedback without changing the model's answer | Unique review ID linked to a run |
| Comparison | Present two attempts on the same image with their reviews | Two run IDs |
| Adapter | Translate the common request into a model or method call | Command arguments and returned metadata |

These are execution records. Pattern labels, geometry, human reference interpretations, numerical inputs, and future outcomes can be added where an experiment needs them.

## Adapter contract

The engine launches an argument list without a shell, sends one JSON request on stdin, and captures stdout and stderr. Adapters must terminate; the runner enforces a timeout.

Example request:

```json
{
  "schema_version": 1,
  "image_path": "absolute path to this run's unchanged input copy",
  "image_sha256": "full SHA256 digest",
  "prompt": "exact question supplied for this run"
}
```

Example successful response on stdout:

```json
{
  "text": "The approach's answer in its own words",
  "metadata": {
    "model": "actual model identifier when applicable",
    "parameters": {}
  },
  "raw_response": {}
}
```

Only `text` is required in the response. Use `metadata` for the model identifier/version, sampling settings, and preprocessing details when available. `raw_response` can hold the original provider response. Diagnostics go to stderr; a failed adapter exits nonzero. Keep credentials in environment variables.

The chat-completions example bridge rejects empty answers and provider finish reasons other than `stop` (when supplied), including token-budget truncation. It preserves rejected provider bytes on stdout for the engine's failure record. Optional `--reasoning-effort` is an explicit adapter setting; omitted means provider default. Successful bridge metadata distinguishes the requested model from the provider-reported model. Older records retain their original semantics and are not rewritten.

The separate Ollama example bridge uses the native `/api/chat` endpoint, unchanged base64 image bytes, and optional `--think true|false|default`. It applies the same final-answer checks and preserves the full provider response. The engine has no provider-specific branches; successful execution says nothing about the scientific correctness of an answer.

There is no required pattern classification format. An adapter can return JSON observations inside its text or optional fields without forcing other approaches to adopt that vocabulary. A later parser produces a derived record and retains the raw answer.

## Saved evidence

The local store holds cases, runs, and reviews. It is excluded from Git by default.

A case retains the imported original. Duplicate bytes have the same case identity. Different renderings have different identities, even when they show the same market episode; the hash identifies the file, not the economic event.

A run retains an input image copy, its prompt snapshot, image hash, request, adapter arguments, timing, status, stdout, stderr, and parsed response when valid. The adapter receives the run copy so accidental preprocessing cannot overwrite the preserved original. Adapter errors, invalid responses, and timeouts leave a failed run that can be inspected. Repeating an attempt always creates a new run.

Reviews accumulate separately. A review can describe a mistake, suggest a correction, or express a preference. Reviewing a visible model answer does not produce an independent human benchmark label.

Matched comparison requires the same image hash. It shows both questions, answers, and feedback. Differences in prompts or model settings remain visible. It assigns no scientific score.

Exact inputs are recoverable. Reproducing a provider's answer also depends on its model version, preprocessing, execution environment, and nondeterminism; retain those details when the adapter exposes them.

## What works first

The first slice is complete when someone can:

- Add an image and retain it after the source file changes.
- Run an adapter and recover the exact prompt and raw response.
- Inspect unsuccessful attempts, including a timeout and invalid adapter output.
- Attach multiple reviews without replacing previous feedback.
- Rerun with a changed question and compare the results.
- Substitute a real vision endpoint through an adapter.

The fixture walkthrough and automated checks establish engineering behavior. A real-chart experiment needs a permitted input, one clear question, an actual model response, and inspection. Follow [data and output permissions](data-rights.md). Synthetic controls diagnose the input path; they do not establish real-chart accuracy or investment value.

After an abrupt restart, `python scripts/check_store.py --store PATH` audits saved evidence without changing it. It reports unfinished records for inspection, including partial record directories. It does not determine whether a running process is alive, repair records, or retry attempts.

## Guidelines for the next agents

Read AGENTS.md before changing the engine. Prefer a small working extension over infrastructure for hypothetical needs.

First connect a chosen vision model and inspect a real saved run. Then improve the friction actually encountered: easier review, better evidence in responses, comparing a few cases, or a representation for a specific observation. Keep each step runnable.

When a recognition task becomes clear, define a small label or geometry format for that task and keep it alongside the original evidence. Training and backtesting consume explicit derived datasets later; neither should silently alter the case, run, or review records.

## Connection to the three goals

- Valuable: every claim can point back to its chart, question, answer, and feedback.
- Interesting: a selected comparison can become a reader challenge or subscriber discussion.
- Useful: another person or agent can run the same workflow with a different model.

This document describes the current implementation boundary and the next practical step. Update it when those change.

