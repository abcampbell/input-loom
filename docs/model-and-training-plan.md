# Model ladder and training experiments

Start with a closed model to establish a working reference path, then compare smaller open/local models on exactly the same frozen inputs and questions. A closed model is a comparator, not ground truth. Human readings and independent reference measurements remain separate evidence.

The requested research bands are **1-2B, 4B, 8B, 16B, 32B, 64B, 128B, larger open models, and closed models**. These are target bands rather than a promise that a suitable checkpoint exists at each exact size. `examples/models.json` provides disabled slots. Choose actual model IDs, revision, modality support, license, quantization, and hardware when filling them in. Record total and active parameters separately for mixture-of-experts/activated-size models; a tag containing “2B” does not establish 2B total parameters. Closed-model parameter counts can remain unknown.

## Choose the input route before training

| Route | First experiment | Useful next failure to inspect |
| --- | --- | --- |
| Native vision-language | Read obvious labels, colors, axes, then a narrow relationship | Wrong text, missed panels, wrong points, imagined markings |
| Structured numerical/text | Use an explicitly captured series/table with original units and timestamps | Wrong alignment, arithmetic, time ordering, omitted context |
| Hybrid vision + series/geometry | Supply image and explicitly selected data/annotation together | Disagreement between plotted evidence and supplied geometry |
| OCR/perception + small reasoning model | Add a separate measured extraction stage when needed | Extraction errors versus reasoning errors; retain intermediate artifacts |

Do not compare parameter counts across these routes without recording the different inputs and preprocessing. A text-only model supplied extracted geometry solves a different task from a native vision model reading pixels. Annotation coordinates need an explicit coordinate frame and image relationship before they become training targets.

## Experiment sequence

1. **Input-path controls, high confidence.** Use generated color/text/coordinate examples with known values. Validate that the live endpoint can actually read the input before interpreting more failures as a need for fine-tuning.
2. **Closed-model baseline and local replication, high confidence.** Use one permitted real example and a fixed question. Save the provider's actual output; collect human readings before revealing it where independent judgment matters. Change one variable at a time.
3. **Small task-specific pilot, high confidence.** Include clear cases, near misses, and ambiguity. Define what counts as an error and which references are independent. Group related market episodes, adjacent windows, crops, and renderings together. Hold evaluation groups aside before prompt selection at scale.
4. **Prompt/examples/retrieval, medium confidence.** Test whether an explicit question, a few permitted examples, or better supplied context fixes the recurring error. Retain input changes, costs, latency, and failures. No numeric accuracy estimate follows from the tiny pilot.
5. **Supervised adaptation, conditional confidence.** Only after a recurring failure, a stable target, permitted labels, and held-out evaluation exist. Test LoRA or quantized-base adapter training on one appropriate small architecture before scaling. Vision encoder, projector, and language decoder adaptation are separate experimental choices. There is no universal module-name or training recipe across model families.
6. **Distillation/preferences/full tuning, lower confidence until evidence.** Teacher outputs need origin and permission tracking and independent evaluation; they are not human truth. Preference tuning needs deliberately collected comparisons, not arbitrary review comments. Full-model fine-tuning and larger-scale training are later options justified by measured failures and hardware.

[PEFT's LoRA documentation](https://huggingface.co/docs/peft/main/en/conceptual_guides/lora) is a starting point for an architecture-specific adapter experiment. No trainer dependency or fine-tuning job is included in this release. Training is not implied by a dataset export.

## Dataset bridge that works now

Create an explicit JSONL label file. Example structure (replace bundle ID and permission evidence):

```json
{"bundle_id":"REPLACE_32_HEX_ID","question":"Compare these two lows","answer":"An independently supplied interpretation","label_origin":"human","group_id":"one-market-episode","split":"train","rights":{"training":"permitted","evidence":"local reference to applicable permission"}}
```

Then:

```powershell
python -m input_loom --store $records export-dataset labels.jsonl --output NEW_DATASET_DIRECTORY
```

The exporter checks declared training permission and an evidence reference, explicit label origin, nonempty question/answer, and explicit train/validation/test split. It rejects group and identical source/prepared-input leakage across splits. It cannot discover that differently rendered market episodes are related; supply meaningful group IDs. It does not verify the legal sufficiency of permission evidence. `human`, `synthetic`, and `model` labels remain distinct. Existing reviews and model outputs are never automatically promoted to labels.

Output is a versioned portable conversation JSONL with content-addressed relative asset paths, origin/split/rights metadata, and a manifest. The demo's single invented example checks the export contract only. It is not a meaningful training collection. Converting this format to a chosen trainer/provider is a next explicit adapter task; test and validation examples must not be fed to the optimizer.

## Resource planning

For dense weights, approximate decimal GB are `parameters_in_billions × bytes_per_weight`. Thus an 8B model's weights alone are about 16 GB at two bytes/weight or 4 GB at four bits/weight. A 128B model's corresponding numbers are about 256 GB or 64 GB. These arithmetic estimates exclude quantization metadata, vision components, activations, KV cache, runtime workspace, optimizer state, and replicas. They are not VRAM requirements or promises that a machine will run/train a given model.

Compare capability against latency, cost, memory, failures, and licensing rather than assuming that more parameters win. Record architecture, checkpoint, quantization, image resolution, prompt, and reasoning budget alongside size. Automatic hardware allocation, model download, and distributed training are outside the implemented slice.

## Provider contracts checked

Hosted adapters follow the official [OpenAI image input guide](https://developers.openai.com/api/docs/guides/images-vision) / [Responses reference](https://developers.openai.com/api/reference/resources/responses/methods/create) and [Claude vision guide](https://platform.claude.com/docs/en/build-with-claude/vision). Local Ollama follows its [chat contract](https://docs.ollama.com/api/chat). Provider support and terms must be checked for the exact chosen model. This repo keeps model IDs configurable instead of treating a transient hosted product name as a parameter-size benchmark.
