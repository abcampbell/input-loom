# Contributor and agent guidelines

Read `docs/engineering-loop.md` and `docs/repo-workbench.md` before changing the engine.

- Preserve original inputs and the relationship of each derived representation to its source.
- Preserve exact prompts, input hashes, adapter settings, raw responses, errors and available model metadata. New attempts receive new records.
- Keep provider-specific execution and parsing behind the adapter boundary.
- Record failures visibly. Never substitute a fixture or another model for an unsuccessful live call.
- Keep feedback separate from answers. Reviews and model outputs do not become independent labels automatically.
- Compare identical frozen inputs and show changed variables. Do not invent accuracy scores.
- Do not execute data-repo scripts or automatically apply a model adviser's suggestions.
- Read credentials from environment variables. Do not commit credentials, personal information, local paths, datasets, experiment stores, or private infrastructure configuration.
- Preserve supported record versions or provide an explicit migration retaining originals.
- Inspect current work before editing shared files; do not remove changes you do not understand.

Run `python -m unittest discover -s tests -v` after engine changes. Add focused checks when behavior can lose evidence, leak excluded inputs, or misrepresent failures. Verify command changes with `python examples/run_demo.py --output NEW_LOCAL_DIRECTORY`.

End changes by stating what works, what was tested, what remains missing and the next smallest useful experiment. Fixtures validate plumbing, not model capability.
