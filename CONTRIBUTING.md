# Contributing

Start with a narrow experiment or a concrete obstacle in the data-to-model loop. Keep the change runnable and preserve the evidence needed to evaluate it.

```sh
python -m unittest discover -s tests -v
python examples/run_demo.py --output ../input-loom-contributor-demo
```

Use a new demo directory. The walkthrough performs no model inference. Optional installation uses `python -m pip install -e .`.

Use invented fixtures in tests. Do not attach private source images, local experiment stores, provider responses, personal information, real credentials, machine-specific paths or internal infrastructure settings to commits or public issues. Authentication tests use deliberately nonfunctional fixture values.

Describe the concrete problem, resulting behavior, checks performed and remaining limits. If a transformation changes model inputs, preserve the original and record the recipe. If a provider fails, keep its failure visible.

Code contributions are licensed under the repository's MIT license. Contributing code does not grant rights to unrelated datasets, model weights or provider outputs.
