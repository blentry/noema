# Libraries and Artifacts

## Component Packages

A package stores `component.json` and the files declared by its definition. `components.load(path)` loads one component. `components.package(path)` reads the component IDs supplied by a package. `components.freeze(definition, directory)` fixes a definition against the declared files in a directory.

The revision is computed from canonical JSON containing the normalized `definition` and `assets`. Each asset maps its package-relative path to a `sha256:` digest. Canonical encoding uses sorted keys and finite JSON values. Files are checked against the declared content identity when loaded and transferred.

A fixed reference identifies both the component ID and revision.

```json
{
  "id": "urn:example:peak-check",
  "revision": "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
}
```

The digest above illustrates the reference shape. Obtain the actual revision from loading, defining or discovering a component.

## Discovery and Resolution

`noema.library/1` uses `library.json` with `entries`. Each entry includes `id`, `revision`, `path`, asset metadata and discoverable contracts. Query by text, concept or claim relation. Optional `metadata.aliases` declares multilingual search terms. Text matching normalizes Unicode and case, and treats hyphens, underscores and whitespace as token boundaries.

Discovery returns deterministic compact pages using a nonnegative `offset` and `limit` from 1 through 100, defaulting to 0 and 20. The low-level `components.discover` page contains `items`, `offset`, `limit`, `total` and `next_offset`. Summary metadata includes identity, revision, version, title, scope, promise, aliases, port names and concepts, and claim summaries. Each item's `match` explains its normalized query, contributing descriptors, rank and exact concept or relation filters. Full schemas, process steps and materials belong to selected inspection. Discovery executes no component code and makes no selection. Use `inspect(component=ref, libraries=[...])` for the selected full definition, typed IR and verified assets.

`components.resolve(reference, libraries, local=...)` resolves an explicit path, identity or pinned reference. Ambiguous identities require an explicit revision. A package can name local component references and recursive `self` calls. An alias in `dependencies` identifies the called component under that local name.

During local development, an alias can point to a sibling file, for example `"dependencies": {"model": "../plant/component.json"}`. Compilation and publication resolve that path relative to the declaring file and bind the child ID and revision. The resulting package remains usable after moving the library. Use local references within a shared package for mutually recursive definitions.

Select the root explicitly. A declared typed method slot can be filled while resuming its waiting run. A component that performs optimization declares its own solver, model, proof and comparison steps.

The public `discover` result has compact `components` and `leads` arrays, pagination metadata under `pages.components` and `pages.leads`, and `selection_required=true`. Enabling a project with `open_project(enabled=true)` indexes its recorded runs as leads. Inspect a chosen lead with `inspect_lead`, then use `select_lead` to record a reference, method or evidence purpose. This explicit selection retains its source and conditions. Imported records require applicable assessment before they support a receiving claim.

## Project Storage

| Path | Content |
| --- | --- |
| `.noema/ledger.sqlite3` | Runs, events, request receipts, frames, questions, findings and artifact references. |
| `.noema/objects/` | Bytes addressed by SHA-256 digest. |
| `.noema/runtimes.json` | Named local runtime profiles. |
| `.noema/physical.sqlite3` | Physical state and reservations when this directory owns that state. |

Artifact values use `{"artifact":"sha256:..."}`. Source records describe provenance, contracts and conditions. Their meaning is separate from the byte object's identity.

## Deliveries and Bundles

`deliver` exports a declared delivery group as `noema.delivery/1`, including its entry files, dependencies and applicable license files. A delivery is useful independently of the server when its declared runtime requirements are met. Preserve all bundled upstream notices.

`export_bundle` creates a `noema.bundle/1` directory with a library, exact dependency closure, optional run records and a complete file digest inventory. `import_bundle` verifies the inventory and component identities before installing the components into the receiving library.

Moving bytes preserves their identity. Applying a method or evidence in a new run still requires appropriate bindings, sources, scope and checks.
