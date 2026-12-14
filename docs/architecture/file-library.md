# Component file library v2

`publish` registers a revision for use in the current project. `admit` adds that revision, its actual dependencies and its materials to a shared library that you can copy or manage with Git. Both operations return the same graph IRI and graph digest. Other projects can use the library without importing the author's goals, execution results or judgments.

## Choosing directories

| Server arguments | Workspace | Component file library |
| --- | --- | --- |
| Neither | `noema/workspace` under the data directory | `noema/library` under the data directory |
| `--workspace W` only | `W` | `W/library` |
| `--library L` only | Default workspace | `L` |
| `--workspace W --library L` | `W` | `L` |

The data directory is `$XDG_DATA_HOME` when it is an absolute path. If it is unset or relative, Noema uses `~/.local/share`. To use an existing library, pass its path to `--library` or symlink the default library directory to it. The MCP server selects these directories at startup. Each tool call identifies the current project directory through `project_root`.

Every request reads `.noema/project.json` in the project directory. On first use, Noema creates the file atomically with an `id` of the form `urn:uuid:...`. Keep the file when moving or renaming the project. Give each new project its own UUID. `open-project` also lists the task notes in `.noema/tasks/`.

`W/projects/<uuid>/` holds the project's `dataset`, `objects`, material filenames and rebuildable `catalog.sqlite3`. The directory name is the UUID without the `urn:uuid:` prefix. Projects share `W/workspace.lock`, the revision disposition log and constraints on the use of physical resources. Changing projects cannot restore a physical item to its previous state.

## Registration and admission

1. Register each material with `blob(file=absolute_path)` and put the returned `ref`, including the digest, in the declaration. Call `publish(kind="knowledge", document=named_jsonld_graph)` or supply `file` in place of `document`. Registration checks the graph, the presence of all materials and their byte digests. It returns `graph`, `digest` and `kind`. Registering identical content again is idempotent. Changed content requires a new revision graph IRI.
2. Call `admit(graph=revision_iri, preview=true)` to inspect `reuse_candidates`, `review` and `library_files`. The comparison covers available revisions in the project and library, excluding the graph under review. Admit any component or standalone implementation dependencies separately first. Supporting declarations that contain neither a component nor an implementation can accompany the revision. Goals, plans and execution records stay in the project.
3. After reviewing the comparison, call `admit(graph=revision_iri, review=preview_digest, decision=author_decision)`. The `decision` object must contain exactly the five nonempty fields shown below. Use an absolute IRI for `author`. The allowed values for `choice` are `create`, `revise`, `refine`, `compose`, `replace` and `complement`.

```json
{
  "author": "urn:author:bench",
  "choice": "complement",
  "reason": "The existing procedure covers permanent mounts only. This one covers probes held in a fixture.",
  "boundary": "One probe held in a fixture at room temperature",
  "evidence_limits": "No calibration data is available at high temperatures."
}
```

If the comparison has changed, `admit` returns `status="review_changed"` and a fresh preview without writing to the library. Review the updated comparison before resubmitting. For a revision already in the library, the operation replays the original preview or admission. A different decision or review digest causes an error.

The receipt contains the author decision record in `admission` and a list of relative paths in `library_files`, including the manifest path. When transferring the library, include the manifest and every file it references.

## Manifest format

`library.json` at the library root lists the revisions currently available. Noema accepts only format 2. An empty manifest has the following form.

```json
{"format":2,"revisions":[]}
```

Each revision entry has the following fields. Paths are relative to the library root. Published files live under `components/`.

| Field | Meaning |
| --- | --- |
| `graph`, `kind` | The unique revision graph IRI and the graph's purpose. Each referenced knowledge, model or ontology revision has its own entry. |
| `path` | The declaration's relative path, `components/<component-or-graph-id>/<revision-id>/declaration.jsonld`. Noema derives the directory names from the IRIs. |
| `digest`, `file_digest` | The SHA-256 of the canonical RDF graph and the SHA-256 of the declaration file's raw bytes, respectively. Both start with `sha256:`. |
| `materials` | An array of entries with `digest` and relative `path`. Files live under `files/` in the revision directory. Each filename starts with the SHA-256 of its contents. The array is empty for a revision with no materials. |
| `admission` | A separate record of the author's decision containing `review`, `reuse_candidates`, `decision` and `digest`. Accompanying support graphs may omit this field. |

A missing or empty directory starts as an empty library. The first admission writes the manifest. A directory that already contains other files must have a valid `library.json`. Noema writes declarations and materials to disk before replacing the manifest atomically.

`review` hashes the object with keys `{graph, digest, reuse_candidates}`. `admission.digest` hashes the object with keys `{graph, digest, review, reuse_candidates, decision}`. In both inputs, `digest` is the graph digest. Serialize the object with `json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2)`, append one newline, compute the SHA-256 of the UTF-8 bytes and prefix the result with `sha256:`.

The admission record stays outside the declaration graph. Comparing a revision during review creates no dependency on it for execution, withdrawal or offline transfer.

## Verification and indexing

When a project first connects to a library or switches library directories, Noema checks the manifest and every entry. It verifies admission records, declaration bytes, RDF graph identities and digests, material lists, material bytes and dependencies. It also checks the revision identity and SHACL shapes of new graphs. After verification it stores the RDF and a manifest snapshot marker in the project. It copies material bytes into the project's `objects` only when needed.

Within a process, Noema recognizes an unchanged manifest by its path, device, inode, size, and nanosecond modification and status-change times. The project records the library root, the manifest's SHA-256 and a digest for each revision entry. When the manifest changes, Noema verifies new and changed entries, checks dependencies of the remaining entries and marks removed revisions. Switching back to an earlier branch triggers verification of restored entries. If synchronization stops before writing the completion marker, the next connection repeats verification.

Ordinary queries verify the library files behind the returned candidates, their descriptions and implementations, and the type witnesses used for matching. Planning checks source files in the actual semantic scope. During execution, Noema checks the manifest and the file metadata for pinned revisions. It rereads and compares SHA-256 digests for files it has yet to verify in this operation and for files whose metadata has changed.

Reading a material also checks its source in the current library, so a project copy cannot hide corruption at the source. If an unused file is damaged while the manifest stays unchanged, verification detects it the next time the file is selected or during a full library audit.

Oxigraph uses RDF subject and object lookups to find types, concepts, ports, implementations and reverse dependencies. Python's SQLite interface provides an FTS5 trigram text index and stores assertion relations and component locations ordered by type. Registration and synchronization update the index incrementally. If the index is missing or out of sync with the project's RDF generation, the first query that needs it rebuilds it from the project RDF. Semantic premises, declaration digests and exported bundles exclude the index.

### Auditing and rebuilding

You can audit the library and rebuild the index independently while holding the project lock. The example uses absolute `Path` objects for `directory` (`W/projects/<uuid>/`), `workspace` (`W`) and `root` (the library root).

```python
from noema import catalog, file_library, graph_workspace

with graph_workspace.open_workspace(directory, lock_root=workspace) as dataset:
    with file_library.locked_library(root, writing=False) as library:
        library.synchronize(dataset, directory, audit=True)
    catalog.refresh(dataset)
```

`audit=True` forces a check of every source file and the corresponding revision digests in the project. `catalog.refresh` builds a fresh index from the project RDF and replaces the existing cache. It can recover a damaged index. To repair the underlying data, supply the original files or byte-identical copies that match the recorded digests.

`catalog.metrics()` returns counters for the current project operation. Entering `open_workspace` resets them. One operation may verify the same revision several times. These counters exclude disk I/O for the database, bundled ontologies and local objects.

| Counters | What they measure |
| --- | --- |
| `manifest_reads`, `manifest_bytes` | Manifest reads and bytes read |
| `graph_reads`, `graph_bytes` | Reads and bytes for library declarations |
| `material_reads`, `material_bytes` | Reads and bytes for library materials |
| `source_bytes` | Sum of `graph_bytes` and `material_bytes` |
| `metadata_checks` | File status checks |
| `synced_graphs`, `indexed_graphs` | Graphs synchronized and graphs indexed |
| `candidate_graphs`, `verified_graphs` | Candidate graphs examined and selected revisions verified |

## Discovery, execution and history

`discover` accepts any combination of `output`, `relation` and `query`. `output` follows type paths for the requested concept. `relation` matches an assertion's relation IRI. `query` performs a case-insensitive substring search across revision IRIs, components and implementations, labels and aliases, scopes, descriptions, ports, claims and verification methods. Use `ontology_graphs` to select domain vocabularies. Shared labels help find candidates. Establishing concept coverage still requires a type witness.

With a positive integer `limit`, Noema filters the candidates, sorts them by component and revision IRI, and returns the first entries. `truncated` indicates whether more candidates remain. `admit` always compares the full set of revisions in scope for the author's review.

Each entry in `candidates` lists its `sources`. A revision can come from `project` (registered or imported here), `library` (the current file library) or both. `delivery` lists the implementations available for delivery, their entry points, environments, licenses, resources and dependencies. `deliver(graph, implementation, directory)` extracts a group of materials without running the implementation.

If the manifest drops a graph or you switch to a branch without it, the library ceases to be a source for that graph. An independent project registration of the same graph remains usable. An explicit `disposition` marking a revision unavailable or withdrawn applies to every project in the workspace that holds it. It blocks new executions and resumptions that depend on the revision. You can retry when availability is restored. Use `impact` to see the affected project records and the reasons, and `inspect(graph=...)` to view the project's retained history.

`discover(output=concept_iri)` also returns `history`, a list of checked results available for handoff within the project. Entries include `execution`, `key`, `concept`, `plan` and `conditions`. Discovery lists distinct executions for the same concept separately and leaves the choice open. To select a delivery explicitly, pass `{concept, execution, key}` in `draft-goal.available`. The goal port records `n:fromExecution` and `n:fromKey`.

For reuse of an individual result or proof, the plan's `n:stageInput` and `n:proofSource` bindings list the actual revision dependencies through `n:usesGraph`. Withdrawal propagates along those dependencies. A goal that explicitly cites a result identifies the binding by execution and key. An independent result from the same execution can lose support without invalidating this one. Noema checks the whole execution for bindings without itemized dependencies and for handoffs through `previous_execution`.

On the `n:Receipt` root, `n:usesGraph` points to the question, proposals, plans and executions for that request. Impact analysis follows the chain of use to the receipt.

To use history across projects, run `export-bundle` in the source project for the selected goals, executions or judgments and their dependencies. Run `import-bundle` explicitly in the receiving project. The shared library stays unchanged and unrelated project history stays behind. See [Transferring an offline bundle](knowledge-and-reuse.md#transferring-an-offline-bundle).
