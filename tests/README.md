# Noema Tests

Process tests exercise the canonical component definition, typed compilation, driver execution, durable ledger, evidence review, libraries and transfer. Run these commands from the repository root.

```bash
uv run --locked python -m tests
uv run --locked python -m tests process
uv run --locked python -m tests release
```

With no argument, the runner executes `process/`, builds a source distribution and a wheel, verifies every packaged file, and installs into a temporary environment. The installed checks exercise all five MCP tools, process recovery across service restarts, changed criteria, immutable judgments, explicit transfer, delivery and the CLI. They also extend an experiment, extract a draft, select a method in another project and resume a typed branch after restarting the service.

`process/test_control.py` covers branch conditions, bounded recursion, finite iteration, cooperative parallel progress and physical state responsibility. Domain programs and their scientific cases live in the separate component library and are checked with its own qualification tools.
