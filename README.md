<p align="center"><img src="docs/assets/noema.svg" width="76" height="76" alt="Noema logo"></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>Explicit engineering processes &nbsp; / &nbsp; Local execution &nbsp; / &nbsp; Scoped evidence</samp></p>
<p align="center"><strong>Core</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components">Components</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui">Terminal viewer</a></p>

<p align="center">
  <strong>English</strong> · <a href="docs/i18n/README.zh-CN.md">简体中文</a> · <a href="docs/i18n/README.zh-TW.md">繁體中文</a> · <a href="docs/i18n/README.ja.md">日本語</a> · <a href="docs/i18n/README.ko.md">한국어</a><br>
  <a href="docs/i18n/README.es.md">Español</a> · <a href="docs/i18n/README.fr.md">Français</a> · <a href="docs/i18n/README.de.md">Deutsch</a> · <a href="docs/i18n/README.pt-BR.md">Português</a> · <a href="docs/i18n/README.ru.md">Русский</a>
</p>

---

**Run an engineering process locally and trace each conclusion to its evidence.**

Noema is a local engineering process kernel for one person and their AI tools. Choose a component or write a definition, bind its inputs, and execute the declared steps. Noema records calls, questions, artifacts, checks and recovery state. Discovery returns candidates for you to select.

A component is a `noema.component/1` JSON definition with typed inputs and outputs, an explicit process and scoped claims. The same definition can describe a first experiment, a reusable method or a complete deliverable. Numerical solvers are ordinary components with declared calls and checks.

## Start Locally

Install Python 3.12 and uv, then install the core.

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
uv run noema open_project --project-root "$PWD" <<<'{}'
```

For MCP, configure your client to launch `.venv/bin/noema-mcp` over stdio. The core works on its own. To browse the optional engineering library, clone it alongside the core and add it to the project. These Bash commands use the current directory as the example project.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
uv run noema open_project --project-root "$PWD" <<<'{"libraries":["../noema-components"]}'
uv run noema discover --project-root "$PWD" <<<'{"query":"longitudinal"}'
```

Execution needs the Python environment or native tools declared by the selected component. [Driver setup](docs/architecture/drivers.md) · [Library qualification](https://github.com/blentry/noema-components/blob/main/docs/qualification/basis.md)

## Make Work Explicit

Suppose a program computes peak displacement and a separate program checks it against a limit. Declare the two programs as `run` steps, bind the limit as an input and attach a claim to the check. The [complete example](docs/architecture/processes.md) includes the definition and Python functions.

```mermaid
flowchart LR
    D[Component definition] --> P[Typed Program]
    I[Inputs and sources] --> R[Run]
    P --> R
    R --> A[Artifacts and events]
    A --> J[Scoped claim judgments]
```

Start with an inline definition or a fixed component reference. Use `mode="preview"` to validate the selected process. Use `mode="run"` to execute it. A typed `ask` step can pause for a fact, assumption, evidence or method choice. Resume the same run with answers. Revise from a base run when the inputs or selected process change.

Changing only the acceptance limit can reuse an unchanged pure computation and rerun its check. A changed input, program, contract or environment invalidates the corresponding cached work. Reads and external actions run fresh. Every reused value retains its source event.

## CLI and MCP

| Command or tool | Purpose |
| --- | --- |
| `open_project` | Open a project, list recent runs and configure its libraries. |
| `discover` | Find component candidates and workspace leads by description, concept or relation. |
| `advance` | `start`, `resume` or `revise` an explicitly selected process. |
| `inspect` | Read runs, events, questions, artifacts and judgments. |
| `operate` | `define`, `qualify`, `publish`, `extract`, `deliver`, `export_bundle`, `import_bundle`, `material`, `configure_runtime`, `inspect_lead`, `select_lead` or `recheck`. |

[Interface guide](docs/architecture/local-interfaces.md)

## Read the Evidence

Process status and scientific judgment are separate. A completed run can report `pass`, `fail`, `conditional`, `unknown` or `conflict` for an individual claim. An intentionally failing scenario can satisfy its qualification case when the expected failure is demonstrated.

Evidence identifies the proposition, actual inputs, scope, code, environment and check events. A declaration of independence has a stated scope and supporting provenance. A selection answer records a choice. Facts, assumptions and evidence retain their own conditions. Simulation records and physical material state remain separate.

Project records live in `.noema/ledger.sqlite3`. Content-addressed bytes live in `.noema/objects/` under SHA-256 identities. Extract reusable definitions and deliver pinned files with their dependencies and licenses. Use bundles to exchange components and run records.

Use `inspect_lead` to read a selected workspace source and `select_lead` to record its use as `reference`, `method` or `evidence`. Selection preserves provenance and conditions. Applying imported evidence in a receiving project requires an explicit claim and applicable checks. `recheck` reassesses recorded evidence without executing scientific code and preserves the original findings.

## Read More

[Architecture](docs/architecture/README.md) · [Process definitions](docs/architecture/processes.md) · [Evidence](docs/architecture/evidence-and-assessment.md) · [Authoring and reuse](docs/architecture/knowledge-and-reuse.md) · [Glossary](CONTEXT.md)

The optional [component library](https://github.com/blentry/noema-components) contains 81 entries with 154 declared cases. These comprise 69 domain definitions with 138 cases, eight studies with no separate cases and four ordinary methods with 16 cases. To check a component, select its `id` and `revision` from `discover`, run `qualify` through `operate` and inspect the case results and recorded environment.

The [terminal viewer](https://github.com/blentry/noema-tui) has a documented design contract.
