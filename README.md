# Input Loom

Weave a data repository into reproducible model experiments.

Point Input Loom at your own repo or folder. Its data scout inventories images, tables, API descriptions, dashboard exports and annotations, then recommends what to try first. Freeze the selected inputs, run a hosted or local model, inspect the answer, change one thing, and compare.

The aim is useful research, interesting experiments, and tools people can run at home. A completed model response is evidence to inspect, not proof that the answer is correct.

## Try it without an API key

Python 3.11 or newer is sufficient. The core has no runtime dependencies.

```sh
python examples/run_demo.py --output ../input-loom-demo
```

Choose a new output directory. The demo creates an invented mixed-data folder, scouts it, freezes inputs, runs two clearly labeled offline fixtures, saves a comparison, exports one synthetic conversation example, and audits the evidence. It performs no model inference or training.

Optional installation from this checkout:

```sh
python -m pip install -e .
input-loom --help
```

The command is also available as `python -m input_loom`. The `chart_punter` Python package and `chart-punter` command remain available for compatibility with existing local records.

## Use your own data

```sh
python -m input_loom --store ../input-loom-records intake ./your-data-repo
# Or: intake https://github.com/OWNER/DATA-REPO.git
```

The result includes an inventory ID and a path to its prioritized report. Review the report, then:

```sh
python -m input_loom --store ../input-loom-records prepare INVENTORY_ID
python -m input_loom --store ../input-loom-records experiment BUNDLE_ID --prompt prompts/first-experiment.txt --models examples/models.json
python -m input_loom --store ../input-loom-records audit
```

Replace the IDs with those returned by the preceding command. Preparation selects the first three ready inputs by default; use repeated `--asset ASSET_ID` to select explicitly. Originals, representations, conversion recipes, prompts, settings, outputs and failures remain inspectable.

The default model matrix enables only the plumbing fixture. To call a real model, copy `examples/models.json` to the ignored `models.local.json`, fill in an exact model ID, and select that profile.

## Hosted and local models

Built-in adapters support OpenAI Responses, Claude Messages, native Ollama and compatible chat-completions endpoints. Credentials come from environment variables: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `CHART_PUNTER_API_KEY` for compatible/local adapters. Do not put credentials in profiles, URLs or source files.

```sh
python -m input_loom --store ../input-loom-records experiment BUNDLE_ID --prompt prompts/first-experiment.txt --models models.local.json --profile closed-openai --allow-hosted
```

Hosted and non-loopback endpoints require `--allow-hosted` for that invocation. Check that selected data can be sent to the chosen service. Local profiles can run without hosted access. Model advice can also help prioritize an inventory; it receives metadata and filenames, has no tools, and does not automatically change your selections.

The research ladder has configurable slots for **1–2B, 4B, 8B, 16B, 32B, 64B, 128B, larger open models and closed baselines**. These are target bands, not a claim that appropriate checkpoints exist at each exact size. Record actual architecture, revision, total/active parameters, quantization and input route when comparing models.

## What works now

- Data scouting from a local directory or HTTPS Git repository, with priority reasons and confidence.
- Preserved image bytes and explicit table/JSON/static-HTML/SVG text representations.
- Deliberate API capture and annotation selection; no execution of data-repo scripts or dashboard JavaScript.
- Frozen multimodal bundles, model sweeps, append-only feedback, matched comparisons and read-only audits.
- Explicit-label dataset export with declared training permission, label origin, and split-leakage checks.

Training execution, automatic dashboard rendering, PDF extraction and distributed scheduling are not implemented. The [model and training plan](docs/model-and-training-plan.md) explains how to choose the next experiment from observed failures.

## Learn more

- [Workbench runbook and input formats](docs/repo-workbench.md)
- [Evidence and adapter contracts](docs/engineering-loop.md)
- [Model ladder and training strategy](docs/model-and-training-plan.md)
- [Data and output permissions](docs/data-rights.md)
- [Contributing](CONTRIBUTING.md)

Run the tests with `python -m unittest discover -s tests -v`. Fixture tests verify plumbing; real model capability needs actual runs and independent inspection. No private datasets, model weights, experiment records, credentials or CI/deployment configuration are included.

## License

Original code and documentation are provided under [MIT](LICENSE). Input datasets, model weights and provider outputs retain their own applicable terms.
