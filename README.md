<p align="center"><img src="docs/assets/noema.svg" width="76" height="76" alt=""></p>

<h1 align="center">Noema</h1>

<p align="center"><strong>NOEMA</strong> &nbsp;·&nbsp; Nested, Ontology-guided Engineering Methods Architecture</p>
<p align="center"><samp>v0.6.0 &nbsp; / &nbsp; Python 3.12 &nbsp; / &nbsp; Java 17 &nbsp; / &nbsp; MCP</samp></p>
<p align="center"><strong>Core</strong> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-components">Components</a> &nbsp; / &nbsp; <a href="https://github.com/blentry/noema-tui">Terminal viewer</a></p>

<p align="center">
  <strong>English</strong> · <a href="docs/i18n/README.zh-CN.md">简体中文</a> · <a href="docs/i18n/README.zh-TW.md">繁體中文</a> · <a href="docs/i18n/README.ja.md">日本語</a> · <a href="docs/i18n/README.ko.md">한국어</a><br>
  <a href="docs/i18n/README.es.md">Español</a> · <a href="docs/i18n/README.fr.md">Français</a> · <a href="docs/i18n/README.de.md">Deutsch</a> · <a href="docs/i18n/README.pt-BR.md">Português</a> · <a href="docs/i18n/README.ru.md">Русский</a>
</p>

---

**Turn an engineering question into a checked, repeatable plan.**

Noema runs locally as a Model Context Protocol (MCP) server. You and your AI assistant define the question, design the approach and decide what counts as evidence. Noema finds compatible methods, runs the work and records which results support each claim.

## Quick start

With Python 3.12, uv, Java 17 and the Codex CLI installed, clone the core and install its locked dependencies.

```bash
git clone https://github.com/blentry/noema.git
cd noema
uv sync --locked
```

To use the published library, clone it next to the core and register the server once.

```bash
git clone https://github.com/blentry/noema-components.git ../noema-components
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp" --library "$PWD/../noema-components"
```

<details>
<summary>Start with the core alone</summary>

```bash
codex mcp add noema -- "$PWD/.venv/bin/noema-mcp"
```

The default local library can be empty. Create a method with `draft-component` and register it in the project with `publish`.

</details>

Start a new Codex session in your engineering directory. With the library attached, try this question before installing any domain solvers.

> Use Noema to find a model for wheel force given acceleration. Can I use it on a cart that continuously unloads as it moves?

The longitudinal model assumes **constant mass**. Retrieval can reveal that limit before you run a calculation. Each implementation declares its own runtime requirements. [Offline setup](https://github.com/blentry/noema-components/blob/main/docs/qualification/offline.md)

## Does storage lower the bill?

> Compare the bill with and without storage. The retailer corrected the settlement price. Which parts of the calculation do we need to repeat?

Both runs use the same metering point. A new settlement price lets Noema reuse the two checked power traces and recalculate the bill. A new dispatch price can change the operating schedule, so the storage run needs a fresh simulation. [Storage comparison](https://github.com/blentry/noema-components/tree/main/authoring/earth/storage-economic-comparison/)

```mermaid
flowchart LR
    G["Goal"] --> P["Candidate routes"]
    K["Methods and prior results"] --> P
    P --> R["Checked plan"] --> X["Execution"] --> E["Evidence"]
    E -.-> K
```

A component can solve a goal on its own or become one step in a larger plan. Semantics describe what it means. Connections determine its role. The goal guides composition, and evidence limits the conclusions you can draw.

## Working with Noema

| MCP tools | What they do |
| --- | --- |
| `open-project` · `explore` | Open a project, find applicable methods and identify missing inputs. |
| `advance` | Ask for the final result. Continue from a receipt with `base` and supply only the `change`. |
| `inspect` | Trace the selected work, reused results and unresolved questions. Use `current=true` to recheck support. |
| `draft-goal` · `propose` · `check-plan` | Specify requirements, compare routes and check a selected sequence. |
| `run` · `resume` · `assess` | Run a checked plan, resume a checkpoint or evaluate a fixed evidence case. |
| `draft-component` · `publish` · `admit` | Draft reusable knowledge, register it locally and review it for library admission. |

> [!NOTE]
> `completed` means the run finished. `accepted` depends on the question. A cheaper feasible alternative answers “Is this optimal?” but fails a requirement that the design must be optimal.

## Projects and handoff

The `.noema/` directory holds the project identity and task notes. The workspace keeps graphs, runs and evidence separate by project UUID. Use `deliver` to obtain an implementation with its dependencies and license. Use `export-bundle` and `import-bundle` to transfer a study with its evidence.

From the core repository, run the behavior tests and verify the source distribution, wheel and installed MCP server.

```bash
uv run --locked python -m tests
```

[Architecture](docs/architecture/README.md) · [MCP reference](docs/architecture/local-interfaces.md) · [Authoring guide](docs/architecture/knowledge-and-reuse.md) · [Evidence](docs/architecture/evidence-and-assessment.md) · [Glossary](CONTEXT.md) · [Tests](tests/README.md)
