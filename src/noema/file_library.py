"""Versioned RDF source files in a local component library. library.json is the commit point."""

from contextlib import contextmanager
from contextvars import ContextVar
import fcntl
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile

from pyoxigraph import Dataset, Literal, NamedNode, Quad, RdfFormat, Store, parse, serialize

from . import bundle, catalog, graph_workspace as ws, ontology
from .knowledge import n
from .rdf import RDF_TYPE
from .validation import validate_graph


MANIFEST = "library.json"
FORMAT = 2
SHAREABLE = {"knowledge", "ontology", "model"}
PINS = {
    n(p)
    for p in (
        "usesGraph",
        "componentGraph",
        "implementationGraph",
        "shapesGraph",
        "portGraph",
        "requiredGraph",
    )
}
BUILTINS = {m["graph"] for m in ontology.modules()}
_CURRENT = ContextVar("locked_library", default=None)
_SNAPSHOT = n("librarySnapshot")
_ENTRY = n("libraryEntry")


def _json(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _digest(raw):
    return "sha256:" + sha256(raw).hexdigest()


def _review(graph, digest, candidates):
    return _digest(_json({"graph": graph, "digest": digest, "reuse_candidates": candidates}))


def _admission(graph, digest, candidates, decision):
    fields = {"author", "choice", "reason", "boundary", "evidence_limits"}
    if (
        not isinstance(decision, dict)
        or set(decision) != fields
        or any(not isinstance(value, str) or not value.strip() for value in decision.values())
        or decision["choice"] not in ws.AUTHOR_CHOICES
    ):
        raise ValueError("Invalid author decision for library admission")
    NamedNode(decision["author"])
    if not isinstance(candidates, list) or any(
        not isinstance(row, dict) or not row.get("component") or row.get("graph") in (None, graph)
        for row in candidates
    ):
        raise ValueError(f"Invalid admission candidates for {graph}")
    record = {
        "review": _review(graph, digest, candidates),
        "reuse_candidates": candidates,
        "decision": decision,
    }
    return {**record, "digest": _digest(_json({"graph": graph, "digest": digest, **record}))}


def _requires_decision(rows, classes):
    return any(
        q.predicate == n("implements") or (q.predicate == RDF_TYPE and q.object in classes)
        for q in rows
    )


def _tag(iri):
    leaf = re.split(r"[:/#]", iri.rstrip("/#"))[-1]
    slug = re.sub(r"[^\w.-]+", "-", leaf).strip(".-")[:48] or "revision"
    return slug + "-" + sha256(iri.encode()).hexdigest()[:16]


def _pins(quads, owners):
    for q in quads:
        if q.predicate in PINS:
            if not isinstance(q.object, NamedNode):
                raise ValueError(f"Expected revision IRI for {q.predicate}")
            yield q.object.value
        elif q.predicate == ontology.OWL_IMPORTS:
            revisions = owners(q.object)
            if len(revisions) != 1:
                raise ValueError(f"Missing or ambiguous library ontology {q.object}")
            yield next(iter(revisions))


def _atomic_file(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def remember_name(workspace, ref, filename):
    target = workspace / "object-names" / ref[7:]
    if not target.exists():
        _atomic_file(target, filename.encode())


@contextmanager
def locked_library(root, *, writing):
    # Lock a stable directory outside the checkout; git replaces the manifest inode.
    parent = root.parent
    if writing:
        parent.mkdir(parents=True, exist_ok=True)
    while not parent.is_dir():
        parent = parent.parent
    fd = os.open(parent, os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX if writing else fcntl.LOCK_SH)
        library = FileLibrary(root)
        token = _CURRENT.set(library)
        try:
            yield library
        finally:
            _CURRENT.reset(token)
    finally:
        os.close(fd)


def current_library(store=None, *, directory=None):
    library = _CURRENT.get()
    if library and (store is None or id(store) == library.store_id) and (
        directory is None or Path(directory) == library.workspace
    ):
        return library
    return None


def _stamp(path):
    catalog.count("metadata_checks")
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Expected a regular file: {path}")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@lru_cache(maxsize=4)
def _manifest(path, stamp):
    raw = path.read_bytes()
    catalog.count("manifest_reads")
    catalog.count("manifest_bytes", len(raw))
    if _stamp(path) != stamp:
        raise ValueError(f"Library changed during operation: {path}")
    document = json.loads(raw)
    if (
        not isinstance(document, dict)
        or type(document.get("format")) is not int
        or document["format"] != FORMAT
        or not isinstance(document.get("revisions"), list)
    ):
        raise ValueError(f"Invalid file library v{FORMAT} manifest {path}")
    entries, fingerprints, materials = {}, {}, {}
    for entry in document["revisions"]:
        graph = NamedNode(entry["graph"]).value
        if graph in entries or entry["kind"] not in SHAREABLE:
            raise ValueError(f"Invalid or repeated library revision {graph}")
        if "admission" in entry:
            record = entry["admission"]
            if not isinstance(record, dict) or record != _admission(
                graph, entry["digest"], record.get("reuse_candidates"), record.get("decision")
            ):
                raise ValueError(f"Invalid admission checksum for {graph}")
        entries[graph] = entry
        fingerprints[graph] = _digest(_json(entry))
        for blob in entry["materials"]:
            materials.setdefault(blob["digest"], blob["path"])
    return raw, _digest(raw), entries, fingerprints, materials


class FileLibrary:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.manifest = self.root / MANIFEST
        self.stamp = _stamp(self.manifest)
        self.store_id = self.workspace = None
        self._checked = {}
        self._selected = {}
        if self.stamp is None:
            if self.root.exists() and (not self.root.is_dir() or any(self.root.iterdir())):
                raise ValueError(f"Expected {self.manifest} in existing nonempty library directory")
            self.snapshot, self.digest, self.entries, self.fingerprints, self.materials = (
                None, "empty", {}, {}, {}
            )
        else:
            self.snapshot, self.digest, self.entries, self.fingerprints, self.materials = (
                _manifest(self.manifest, self.stamp)
            )

    def check_snapshot(self):
        if _stamp(self.manifest) != self.stamp:
            raise ValueError(f"Library changed during operation: {self.manifest}")

    def _read(self, relative, digest, role, *, require_bytes=False):
        path = self.path(relative)
        stamp = _stamp(path)
        if not require_bytes and stamp is not None and self._checked.get(relative) == (stamp, digest):
            return
        raw = path.read_bytes()
        catalog.count(role + "_reads")
        catalog.count(role + "_bytes", len(raw))
        catalog.count("source_bytes", len(raw))
        if _digest(raw) != digest or _stamp(path) != stamp:
            raise ValueError(f"Library {role} checksum mismatch: {path}")
        self._checked[relative] = (stamp, digest)
        return raw

    def read_material(self, ref, *, require_bytes):
        self.check_snapshot()
        path = self._selected.get(ref, self.materials[ref])
        return self._read(path, ref, "material", require_bytes=require_bytes)

    def check_execution(self, pins):
        """Check only selected files between workflow steps, including external Git changes."""
        self.check_snapshot()
        for iri in pins:
            entry = self.entries[iri]
            self._read(entry["path"], entry["file_digest"], "graph")
            for item in entry["materials"]:
                self._read(item["path"], item["digest"], "material")
                self._selected[item["digest"]] = item["path"]
            catalog.count("verified_graphs")
        self.check_snapshot()

    def path(self, relative):
        path = Path(relative)
        if (
            path.is_absolute()
            or not path.parts
            or path.parts[0] != "components"
            or ".." in path.parts
        ):
            raise ValueError(f"Invalid library path {relative}")
        target = (self.root / path).resolve()
        if not target.is_relative_to(self.root) or target != self.root / path:
            raise ValueError(f"Invalid library path {target}")
        return target

    def synchronize(self, store, workspace, *, audit=False):
        """Validate changed entries under the workspace lock before advancing its snapshot."""
        self.store_id, self.workspace = id(store), Path(workspace)
        key = str(self.root) + "\n" + self.digest
        marker = Quad(ws.REGISTRY, _SNAPSHOT, Literal(key), ws.REGISTRY)
        if audit:
            self._checked.clear()
        elif marker in store:
            self.check_snapshot()
            return
        prior = list(store.quads_for_pattern(ws.REGISTRY, _SNAPSHOT, None, ws.REGISTRY))
        if not prior and not self.entries and not any(
            store.quads_for_pattern(ws.REGISTRY, ws.INDEXED, None, ws.REGISTRY)
        ):
            self.check_snapshot()
            return
        old = {}
        for q in store.quads_for_pattern(ws.REGISTRY, _ENTRY, None, ws.REGISTRY):
            graph, fingerprint = json.loads(q.object.value)
            old[graph] = (fingerprint, q)
        same_root = not audit and len(prior) == 1 and prior[0].object.value.rpartition("\n")[0] == str(self.root)
        changed = {g for g, digest in self.fingerprints.items()
                   if not same_root or g not in old or digest != old[g][0]}
        removed = old.keys() - self.entries.keys()
        staged = Store()
        new = {}
        current = {NamedNode(g) for g in self.entries}
        for iri in sorted(changed):
            entry = self.entries[iri]
            graph = NamedNode(iri)
            raw = self._read(entry["path"], entry["file_digest"], "graph", require_bytes=True)
            known = next(store.quads_for_pattern(graph, ws.DIGEST, None, ws.REGISTRY), None)
            kind = Literal(entry["kind"])
            if known and (
                known.object != Literal(entry["digest"])
                or Quad(graph, ws.KIND, kind, ws.REGISTRY) not in store
            ):
                raise ValueError(f"Conflicting library revision {iri}")
            if known and ws.fingerprint(store.quads_for_pattern(None, None, None, graph)) != entry["digest"]:
                raise ValueError(f"Workspace graph checksum mismatch for {iri}")
            if not known and store.contains_named_graph(graph):
                raise ValueError(f"Library graph identity already in use: {iri}")
            # Also check the RDF digest: a checksum edited alongside a file cannot
            # change the meaning of an existing graph IRI.
            rows = ws.jsonld(json.loads(raw))
            if (
                len(rows) == 0
                or any(q.graph_name != graph for q in rows)
                or ws.fingerprint(rows) != entry["digest"]
            ):
                raise ValueError(f"Library graph checksum or identity mismatch: {entry['path']}")
            refs = bundle.blob_refs(rows)
            blobs = entry["materials"]
            if {blob["digest"] for blob in blobs} != refs or len(blobs) != len(refs):
                raise ValueError(f"Library material list differs for {iri}")
            for blob in blobs:
                self._read(blob["path"], blob["digest"], "material")
            if not known:
                staged.extend(rows)
                staged.extend(
                    [
                        Quad(graph, ws.KIND, kind, ws.REGISTRY),
                        Quad(graph, ws.DIGEST, Literal(entry["digest"]), ws.REGISTRY),
                    ]
                )
                new[graph] = entry["digest"]
        bundle._check_identities(staged, new, store)
        for graph in new:
            bundle._validate_registration(staged, graph, new)
        self._validate(store, staged, current, new, changed, removed)
        self.check_snapshot()
        if marker in store:
            catalog.count("synced_graphs", len(changed))
            return
        # With no completion marker a retry revalidates the entire checkout.
        for q in prior:
            store.remove(q)
        for iri in removed | changed.intersection(old):
            store.remove(old[iri][1])
        additions = [Quad(ws.REGISTRY, _ENTRY, Literal(json.dumps([g, self.fingerprints[g]])),
                          ws.REGISTRY) for g in changed]
        for graph in new:
            additions.extend(staged.quads_for_pattern(None, None, None, graph))
            additions.extend(bundle._registry(staged, graph))
        indexed = {
            q.object for q in store.quads_for_pattern(ws.REGISTRY, ws.INDEXED, None, ws.REGISTRY)
        }
        absent = indexed - current
        for graph in current - indexed:
            additions.append(Quad(ws.REGISTRY, ws.INDEXED, graph, ws.REGISTRY))
        for q in list(store.quads_for_pattern(ws.REGISTRY, ws.ABSENT, None, ws.REGISTRY)):
            if q.object not in absent:
                store.remove(q)
            else:
                absent.remove(q.object)
        additions.extend(Quad(ws.REGISTRY, ws.ABSENT, graph, ws.REGISTRY) for graph in absent)
        catalog.extend(store, [*additions, marker], new)
        catalog.count("synced_graphs", len(changed))

    def _validate(self, store, staged, current, new, changed, removed):
        from .validation import SHAPES_GRAPH, SUBCLASS, EQUIVALENT

        # Resolve imports globally only for ontology headers. A removed revision may
        # still have users in the unchanged part of this manifest.
        imports = ontology.ImportIndex(store, BUILTINS)
        for iri in self.entries:
            imports.owners[iri].add(iri)
        for db in (store, staged):
            for q in db.quads_for_pattern(None, RDF_TYPE, ontology.OWL_ONTOLOGY, None):
                if q.graph_name in current:
                    imports.owners[q.subject.value].add(q.graph_name.value)
                    for v in db.quads_for_pattern(q.subject, ontology.OWL_VERSION_IRI, None, q.graph_name):
                        imports.owners[v.object.value].add(q.graph_name.value)
        for db in (store, staged):
            for q in db.quads_for_pattern(None, ontology.OWL_IMPORTS, None, None):
                if q.graph_name in current:
                    list(_pins([q], imports.resolve))
        for iri in removed:
            for prop in PINS:
                for q in store.quads_for_pattern(None, prop, NamedNode(iri), None):
                    if q.graph_name in current:
                        raise ValueError(f"Missing library dependency {iri} of {q.graph_name}")
        extra = [q for prop in (SUBCLASS, EQUIVALENT)
                 for q in staged.quads_for_pattern(None, prop, None, None)]
        scope = current | set(map(NamedNode, BUILTINS))
        classes = catalog.component_classes(store, graphs=scope, proposal=extra, inactive=())
        if extra:
            for cls in classes:
                for q in store.quads_for_pattern(None, RDF_TYPE, cls, None):
                    if q.graph_name in current and "admission" not in self.entries[q.graph_name.value]:
                        raise ValueError(f"Missing admission for {q.graph_name}")
        if new:
            staged.extend(store.quads_for_pattern(None, None, None, SHAPES_GRAPH))
        for iri in sorted(changed):
            graph = NamedNode(iri)
            db = staged if graph in new else store
            rows = Dataset(db.quads_for_pattern(None, None, None, graph))
            if _requires_decision(rows, classes) and "admission" not in self.entries[iri]:
                raise ValueError(f"Missing admission for {graph}")
            for dep in _pins(rows, imports.resolve):
                if dep not in self.entries and dep not in BUILTINS:
                    raise ValueError(f"Missing library dependency {dep} of {iri}")
            if graph in new:
                for q in rows.quads_for_subject(graph):
                    if q.predicate == n("shapesGraph") and q.object not in new:
                        staged.extend(store.quads_for_pattern(None, None, None, q.object))
                        staged.extend(bundle._registry(store, q.object))
                roots = {q.subject for q in rows if q.predicate == RDF_TYPE and q.object in classes}
                validate_graph(staged, graph, rows, ws.COMPONENT, roots)

    def prepare(self, store, workspace, root):
        """Collect only declared revision pins and the byte references in those graphs."""
        entries, files = {}, {}
        pending = [root]
        imports = ontology.Closure(store)
        classes = catalog.component_classes(store)
        while pending:
            graph = pending.pop()
            iri = graph.value
            if iri in entries or iri in BUILTINS:
                continue
            kind_row = next(store.quads_for_pattern(graph, ws.KIND, None, ws.REGISTRY), None)
            if not kind_row or kind_row.object.value not in SHAREABLE:
                raise ValueError(f"Missing shareable library dependency {iri}")
            kind = kind_row.object.value
            rows = Dataset(store.quads_for_pattern(None, None, None, graph))
            digest = ws.fingerprint(rows)
            if Quad(graph, ws.DIGEST, Literal(digest), ws.REGISTRY) not in store:
                raise ValueError(f"Graph checksum mismatch for {graph}")
            pending.extend(NamedNode(g) for g in _pins(rows, imports.owners))
            if iri in self.entries:
                self.check_execution([iri])
                entries[iri] = self.entries[iri]
                continue
            if graph != root and _requires_decision(rows, classes):
                raise ValueError(f"Admit component or implementation dependency first: {iri}")
            owners = sorted(
                {
                    q.subject.value
                    for q in rows
                    if (q.predicate == RDF_TYPE or q.predicate == n("implements"))
                    and isinstance(q.subject, NamedNode)
                    and any(
                        item.predicate == ws.VERSION for item in rows.quads_for_subject(q.subject)
                    )
                }
            )
            folder = f"components/{_tag(owners[0] if owners else iri)}/{_tag(iri)}"
            path = folder + "/declaration.jsonld"
            ordered = parse(ws.canonical_bytes(rows), format=RdfFormat.N_QUADS)
            files[path] = _json(json.loads(serialize(ordered, format=RdfFormat.JSON_LD)))
            materials = []
            for ref in sorted(bundle.blob_refs(rows)):
                raw = ws.read_blob(workspace, ref)
                source = workspace / "object-names" / ref[7:]
                name = source.read_text() if source.exists() else "material"
                name = re.sub(r"[^\w.-]", "_", name)[:100] or "material"
                blob_path = f"{folder}/files/{ref[7:]}-{name}"
                files[blob_path] = raw
                materials.append({"digest": ref, "path": blob_path})
            entries[iri] = {
                "graph": iri,
                "kind": kind,
                "path": path,
                "digest": digest,
                "file_digest": _digest(files[path]),
                "materials": materials,
            }
        return entries, files

    def commit(self, entries, files):
        added = {iri: entry for iri, entry in entries.items() if iri not in self.entries}
        if not added:
            return None
        if self.snapshot is None:
            self.root.mkdir(parents=True, exist_ok=True)
            if any(self.root.iterdir()):
                raise ValueError(f"Expected an empty library at {self.root}")
            _atomic_file(self.manifest, _json({"format": FORMAT, "revisions": []}))
        elif self.manifest.read_bytes() != self.snapshot:
            raise ValueError(f"Library changed during publication: {self.manifest}")
        created = []
        old_manifest = self.manifest.read_bytes()

        new_manifest = _json(
            {
                "format": FORMAT,
                "revisions": sorted(
                    (self.entries | added).values(), key=lambda item: item["graph"]
                ),
            }
        )

        def undo():
            if self.manifest.is_file() and self.manifest.read_bytes() == new_manifest:
                _atomic_file(self.manifest, old_manifest)
            for path in reversed(created):
                path.unlink(missing_ok=True)

        try:
            for relative, raw in files.items():
                path = self.path(relative)
                if path.exists() and path.read_bytes() == raw:
                    continue
                if path.exists():
                    raise ValueError(f"Conflicting published file {path}")
                created.append(path)
                _atomic_file(path, raw)
            if self.manifest.read_bytes() != old_manifest:
                raise ValueError(f"Library changed during publication: {self.manifest}")
            _atomic_file(self.manifest, new_manifest)
        except BaseException:
            undo()
            raise
        return undo


def _paths(entry):
    return [entry["path"], *(item["path"] for item in entry["materials"])]


def admit(library, store, workspace, graph, *, preview=False, review=None, decision=None):
    """Freeze a reviewed declaration and its materials without amending the revision."""
    from .governance import unavailable_graphs
    from .library_graph import related

    node = NamedNode(graph)
    if preview and (review is not None or decision is not None):
        raise ValueError("Preview does not accept an author decision or review")
    if not preview and (review is None or decision is None):
        raise ValueError("Admission requires a preview review and author decision")
    if not ws.sources(store, node) or graph in unavailable_graphs(store):
        raise ValueError(f"Unknown or unavailable revision: {graph}")
    entries, files = library.prepare(store, workspace, node)
    if graph not in entries:
        raise ValueError(f"Not a shareable revision: {graph}")
    entry = entries[graph]
    digest = entry["digest"]
    if graph in library.entries:
        if "admission" not in entry:
            raise ValueError(f"Already included as an auxiliary dependency: {graph}")
        record = entry["admission"]
        candidates = record["reuse_candidates"]
        current = record["review"]
        if not preview and (review != current or decision != record["decision"]):
            raise ValueError("Admission replay requires the original review and author decision")
    else:
        rows = Dataset(store.quads_for_pattern(None, None, None, node))
        candidates = related(store, rows)
        current = _review(graph, digest, candidates)
    result = {
        "graph": graph,
        "kind": entry["kind"],
        "digest": digest,
        "review": current,
        "reuse_candidates": candidates,
        "library_files": sorted({MANIFEST, *(p for e in entries.values() for p in _paths(e))}),
    }
    if preview or review != current:
        return {**result, "preview": True, "status": "preview" if preview else "review_changed"}
    if graph not in library.entries:
        record = _admission(graph, digest, candidates, decision)
        entry["admission"] = record
        library.commit(entries, files)
    return {**result, "admission": record}
