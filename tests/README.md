# Noema tests

The tests are grouped by behavior. Shared fixtures live in `support/` and release acceptance checks in `release/`. Run the following commands from the repository root.

```bash
uv run --locked python -m tests
uv run --locked python -m tests knowledge
uv run --locked python -m tests semantics
uv run --locked python -m tests planning
uv run --locked python -m tests execution
uv run --locked python -m tests evidence
uv run --locked python -m tests interfaces
uv run --locked python -m tests release
```

With no argument, the test runner runs all six behavior groups, then builds a source distribution and a wheel from the current working tree. In a clean environment, it checks the installed MCP process, recovery across processes, and the recorded judgments. Use `release` to run just the release checks.

## Where tests belong

- `knowledge/` covers the file library, publication, reuse reviews, governance, and offline bundles.
- `semantics/` covers RDF, the scope of BFO reasoning, inference, ontology adaptation, and SysML/KerML imports.
- `planning/` covers retrieval, connections, candidate routes, implementation selection, and planning across stages.
- `execution/` covers workflow runs, CWL, port values, external actions, and recovery.
- `evidence/` covers qualification, scope, measurement, reuse of scientific evidence, and judgments based on that evidence.
- `interfaces/` covers the MCP protocol, project directories, and local interfaces.
- `support/` contains only builders and fixtures shared across groups. Keep test assertions in the tests themselves.
- `release/` checks the distribution manifests and runs acceptance tests after installation.

Add each new test to the group closest to the behavior it exercises. For shared data, extend the fixture interfaces in `support/` so test modules can stay independent of one another.
