# Input Loom workbench

A local-first workbench for scouting data, preparing explicit multimodal inputs, and comparing model attempts. Original code and documentation are available under the [MIT license](../LICENSE). Input data, model weights, and provider outputs have their own rights and terms.

## The loop

```mermaid
flowchart LR
    R[Local folder or HTTPS Git repo] --> S[Read-only data scout]
    S --> I[Inventory: kinds, reasons, confidence]
    I --> A[Optional model advice on metadata]
    I --> P[Select and prepare inputs]
    P --> B[Frozen bundle and conversion recipes]
    B --> M[Hosted or local model adapters]
    M --> E[Answers, failures, exact evidence]
    E --> C[Review and matched comparison]
    C --> Q[Next question]
    E --> L[Explicit labels and permission evidence]
    L --> D[Dataset export with split checks]
```

## What the data agent does

`intake SOURCE` inspects bounded files without executing source scripts. A local directory works without Git; Git is needed for remote pointers and Git ignore handling. Remote inputs are HTTPS Git repository URLs without embedded credentials; the checkout is shallow, hooks are disabled, and submodules are not fetched. A commit ID is recorded when available; local/uncommitted file content is identified by its own hash, not assumed equal to that commit.

The offline scout recognizes image signatures, UTF-8 CSV/TSV, JSON/JSONL, possible time-series columns, API descriptions, dashboard specifications/HTML exports, SVG, and possible point/line annotations. It records priorities, confidence, readiness, source paths, hashes, size limits, skipped files, and conversion suggestions. These are heuristics about format/readiness, not an assessment of scientific usefulness or permissions. Column names can suggest a time series without proving its meaning.

`advise INVENTORY --models models.local.json --profile PROFILE` asks a configured model for a shortlist and first experiment. It supplies **inventory metadata and filenames, not file contents**. Hosted advice still needs `--allow-hosted`; filenames can themselves be private. The model has no tools, cannot execute the repo, and its text does not automatically change selections, classifications, or permissions. The default offline scout works without a model or key.

Git metadata, common dependency/environment directories, links/junctions, credential-like filenames, and Git-ignored files are skipped. Possible embedded credentials make a recognized text asset ineligible for preparation. These checks are not a complete secret detector: inspect selected data before sending it to another service. Defaults bound scans to 2,000 candidate files and 20 MB per file; limit exhaustion is explicit.

## Input representations

| Found input | Prepared model input now | What remains explicit |
| --- | --- | --- |
| PNG, JPEG, WebP | Unchanged image bytes | No silent crop, cleanup, resize, OCR, or relabeling |
| CSV/TSV/time-series table | Column names and row arrays as JSON text; numeric strings preserved | Default 200-row / 20,000-character limits; truncation recorded |
| JSON/JSONL/API response snapshot | Canonical JSON text | No implicit endpoint fetch or semantic field rewriting |
| Dashboard HTML export | Static text, excluding script/style | JavaScript does not run; rendered geometry needs a separate screenshot |
| Dashboard/plot JSON | Data/layout text | A screenshot and an underlying series are different representations |
| SVG/chart lines | SVG text | Rasterization is not implemented; record an explicit derived artifact if adding it |
| Point/line annotations | JSON text, only after explicit selection and `--include-annotations` | Select its related image explicitly; no coordinate-system guesses |
| Reviews, reference answers, future outcomes | Excluded by default | Require explicit selection and `--allow-reference`; deliberate non-blind experiments stay identifiable |
| PDF or unsupported binary | Reported as needing conversion | PDF/page extraction and custom converters are not implemented |

Each prepared bundle stores original selected bytes in `sources/`, model representations in `inputs/`, source hashes, and conversion recipes. Source changes after scouting fail preparation visibly. A new transform or representation gets a new bundle. A bundle contains no implicit reviews or source context. Preparation does not grant rights to train or publish.

## Capture an API deliberately

```powershell
python -m input_loom --store $records capture-api https://YOUR-DATA-API/series
```

This is a bounded GET, not arbitrary API execution. Set `CHART_PUNTER_DATA_TOKEN` for bearer authentication; do not put credentials in a URL. The capture saves raw response bytes, URL, time, HTTP status, content type, and hash. Failed/oversized responses remain visible. Scout the returned capture directory to prepare its response file; provenance metadata is not treated as observations. Discovered OpenAPI files only suggest a capture step. Cross-authority redirects are refused rather than forwarding credentials.

## Models, comparison, and feedback

`examples/models.json` holds named profiles and the requested research ladder. The only enabled default is a clearly marked fixture. Select one profile with `--profile`, or enable several to run a sequential sweep on the same frozen bundle. Profiles specify exact model/endpoint, image capability, token/time budget, optional thinking controls, revision, parameter counts, and quantization. Placeholders fail before inference; unavailable providers fail visibly. There is no silent fallback to a fixture or another model.

Built-in providers are OpenAI Responses, Claude Messages, native Ollama, and vision chat-completions endpoints. Non-loopback endpoints, including LAN servers, require `--allow-hosted` for that invocation. That flag acknowledges data transfer; it is not a legal permission grant. API keys are read from environment variables and never put into saved profile fields. Empty, truncated, or incomplete responses fail while retaining the provider bytes. OpenAI requests set `store=false`; this is a request parameter, not a claim about all provider retention policies.

```powershell
python -m input_loom --store $records review-attempt ATTEMPT_ID --author local --comment "The second point was misread."
python -m input_loom --store $records compare-attempts LEFT_ATTEMPT RIGHT_ATTEMPT --output NEW_COMPARISON.md
python -m input_loom --store $records audit
```

Reviews append separately; they never overwrite an answer or become labels automatically. Comparisons require an identical prepared bundle digest and show exact questions, profiles, outputs/failures, and reviews. Execution success does not imply correctness. Model sweeps compare evidence, not a fabricated accuracy leaderboard.

## Saved contracts

The original `cases/`, `runs/`, and `reviews/` schema version 1 remains supported. New `inventories/`, `bundles/`, `attempts/`, `experiments/`, `captures/`, and separate `attempt_reviews/` records are version 1 contracts. Prepared-input adapters receive a version **2** request with `prompt`, `bundle_sha256`, and an explicit list of image/text paths, MIME types, source paths, and hashes. Adapters also accept the older image request. Old example adapters remain available for old runs.

An attempt copies inputs, captures its exact prompt, profile, adapter command, environment/version metadata, request, stdout/stderr, output, and final failure/success state. A restart may leave a running record; the audit reports it without rewriting or retrying it. New model attempts are always new records. Each machine needs its own local store; there is no shared queue or multi-writer swarm service.

## Validation and limits

`python examples/run_demo.py --output NEW_DIRECTORY` is the complete offline CLI walkthrough. It validates routing and evidence contracts, not model capability. The test suite additionally exercises real HTTP serialization for all four provider shapes, exact image bytes, text inputs, raw failures, labels/reference separation, source mutation, split leakage, and the read-only audit. Hosted live calls require operator-configured model IDs and API keys; test-server results must not be described as live closed-model performance.

The core and source demo require no runtime dependencies. Optional package installation uses pip. If the selected Python lacks pip, create an isolated environment with `python -m venv .venv`. Build and store experiment evidence outside shared synchronization directories.

Fine-tuning execution, automatic dashboard browsing/rendering, PDF extraction, arbitrary remote file downloads, and distributed scheduling are not implemented. The portable dataset export and [research plan](model-and-training-plan.md) prepare the next concrete experiments without choosing a universal chart taxonomy or trainer architecture.
