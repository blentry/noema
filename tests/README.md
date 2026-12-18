# Noema Tests

Process tests exercise the canonical component definition, typed compilation, driver execution, durable ledger, evidence review, libraries and transfer. Run these commands from the repository root.

```bash
uv run --locked python -m tests
uv run --locked python -m tests process
uv run --locked python -m tests release
```

With no argument, the runner executes `process/`, builds a source distribution and a wheel, verifies every packaged file, and installs into a temporary environment. The installed checks exercise all five MCP tools, process recovery across service restarts, changed criteria, immutable judgments, explicit transfer, delivery and the CLI. They also extend an experiment, extract a draft, select a method in another project and resume a typed branch after restarting the service.

`process/test_control.py` covers branch conditions, bounded recursion, finite iteration, cooperative parallel progress and physical state responsibility. Domain programs and their scientific cases live in the separate component library and are checked with its own qualification tools.

`process/test_recheck_io.py` measures real SQLite records, file reads and checksum work through `evidence.recheck`. It checks shared material and snapshots, explicit citations, unrelated history, withdrawal and restoration, and changes to package, runtime and tool files. To compare the current reassessment with its read caches disabled, run the test-side measurement script.

```bash
uv run --locked python -m tests.release.measure_recheck
```

The script compares complete reassessment results and reports deterministic reading work. It executes no scientific code during reassessment and introduces no persistent cache or production metrics endpoint. See [Evidence and Assessment](../docs/architecture/evidence-and-assessment.md#read-work-within-a-reassessment) for the measured scope and limitations.
