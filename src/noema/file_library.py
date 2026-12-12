"""Versioned RDF source files in a local component library. library.json is the commit point."""

from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from pyoxigraph import Dataset, Literal, NamedNode, Quad, RdfFormat, Store, parse, serialize

from . import bundle, graph_workspace as ws, ontology
from .knowledge import n
from .rdf import RDF_TYPE
from .validation import component_classes, validate_graph


MANIFEST = "library.json"
INDEXED = n("indexedLibraryRevision")
ABSENT = n("absentLibraryRevision")
BLOB = "urn:noema:blob:"
PINS = {
    n(p) for p in ("usesGraph", "componentGraph", "implementationGraph", "shapesGraph", "portGraph")
}
BUILTINS = {m["graph"] for m in ontology.modules()}


def _json(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode()


def _digest(raw):
    return "sha256:" + sha256(raw).hexdigest()


def _tag(iri):
    leaf = re.split(r"[:/#]", iri.rstrip("/#"))[-1]
    slug = re.sub(r"[^\w.-]+", "-", leaf).strip(".-")[:48] or "revision"
    return slug + "-" + sha256(iri.encode()).hexdigest()[:16]


def _refs(quads):
    refs = set()
    for q in quads:
        for term in (q.subject, q.object):
            if isinstance(term, NamedNode) and term.value.startswith(BLOB):
                refs.add(term.value[len(BLOB) :])
        if isinstance(q.object, Literal) and q.object.datatype == bundle._JSON:
            refs.update(bundle._files(json.loads(q.object.value)))
    return refs


def _pins(quads, imports):
    for q in quads:
        if q.predicate in PINS:
            if not isinstance(q.object, NamedNode):
                raise ValueError(f"Expected revision IRI for {q.predicate}")
            yield q.object.value
        elif q.predicate == ontology.OWL_IMPORTS:
            owners = imports.resolve(q.object)
            if len(owners) != 1:
                raise ValueError(f"Missing or ambiguous library ontology {q.object}")
            yield owners[0]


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
        yield FileLibrary(root)
    finally:
        os.close(fd)


class FileLibrary:
    def __init__(self, root):
        self.root = root
        self.manifest = root / MANIFEST
        self.snapshot = self.manifest.read_bytes() if self.manifest.is_file() else None
        self.entries = {}
        self.unavailable = set()
        if self.snapshot is None:
            if root.exists() and (not root.is_dir() or any(root.iterdir())):
                raise ValueError(f"Expected {self.manifest} in existing nonempty library directory")
            return
        document = json.loads(self.snapshot)
        if (
            not isinstance(document, dict)
            or type(document.get("format")) is not int
            or document["format"] != 1
            or not isinstance(document.get("revisions"), list)
        ):
            raise ValueError(f"Invalid file library v1 manifest {self.manifest}")
        if self.manifest.is_symlink():
            raise ValueError(f"Expected a regular manifest: {self.manifest}")
        for entry in document["revisions"]:
            graph = NamedNode(entry["graph"]).value
            if graph in self.entries or entry["kind"] not in ws.KINDS:
                raise ValueError(f"Invalid or repeated library revision {graph}")
            self.entries[graph] = entry

    def check_snapshot(self):
        current = self.manifest.read_bytes() if self.manifest.is_file() else None
        if current != self.snapshot:
            raise ValueError(f"Library changed during operation: {self.manifest}")

    def check_execution(self, pins):
        """Check only selected files between workflow steps, including external Git changes."""
        self.check_snapshot()
        for iri in pins:
            entry = self.entries[iri]
            paths = [(entry["path"], entry["file_digest"])]
            paths.extend((item["path"], item["digest"]) for item in entry["materials"])
            for relative, digest in paths:
                path = self.path(relative)
                if _digest(path.read_bytes()) != digest:
                    raise ValueError(f"Library checksum mismatch: {path}")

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

    def synchronize(self, store, workspace):
        """Verify the checkout before publishing its projection into this workspace."""
        staged = Store()
        new, objects = {}, {}
        current = {NamedNode(g) for g in self.entries}
        imports = ontology.ImportIndex(store, BUILTINS)
        for iri in self.entries:
            imports.owners[iri].add(iri)
        dependencies = {}
        for iri, entry in self.entries.items():
            graph = NamedNode(iri)
            path = self.path(entry["path"])
            raw = path.read_bytes()
            if _digest(raw) != entry["file_digest"]:
                raise ValueError(f"Library file checksum mismatch: {path}")
            known = next(store.quads_for_pattern(graph, ws.DIGEST, None, ws.REGISTRY), None)
            kind = Literal(entry["kind"])
            if known and (
                known.object != Literal(entry["digest"])
                or Quad(graph, ws.KIND, kind, ws.REGISTRY) not in store
            ):
                raise ValueError(f"Conflicting library revision {iri}")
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
                raise ValueError(f"Library graph checksum or identity mismatch: {path}")
            for q in rows:
                if q.predicate == RDF_TYPE and q.object == ontology.OWL_ONTOLOGY:
                    imports.owners[q.subject.value].add(iri)
                    for version in rows.quads_for_subject(q.subject):
                        if version.predicate == ontology.OWL_VERSION_IRI:
                            imports.owners[version.object.value].add(iri)
            dependencies[iri] = [
                q for q in rows if q.predicate in PINS or q.predicate == ontology.OWL_IMPORTS
            ]
            refs = _refs(rows)
            blobs = entry["materials"]
            if {blob["digest"] for blob in blobs} != refs or len(blobs) != len(refs):
                raise ValueError(f"Library material list differs for {iri}")
            for blob in blobs:
                material = self.path(blob["path"])
                data = material.read_bytes()
                if _digest(data) != blob["digest"]:
                    raise ValueError(f"Library material checksum mismatch: {material}")
                objects[blob["digest"]] = data
            if not known:
                staged.extend(rows)
                staged.extend(
                    [
                        Quad(graph, ws.KIND, kind, ws.REGISTRY),
                        Quad(graph, ws.DIGEST, Literal(entry["digest"]), ws.REGISTRY),
                    ]
                )
                record = NamedNode(iri + "/author-decision")
                if any(staged.quads_for_pattern(None, n("authorDecision"), record, graph)):
                    staged.extend(bundle._review_metadata(staged, graph, record))
                new[graph] = entry["digest"]
        for iri, pins in dependencies.items():
            for dep in _pins(pins, imports):
                if dep not in self.entries and dep not in BUILTINS:
                    raise ValueError(f"Missing library dependency {dep} of {iri}")
        if new:
            bundle._check_identities(staged, new, store)
            for graph in new:
                bundle._validate_registration(staged, graph, new)
            # Shapes and subclass axioms may be supplied by another revision.
            for graph in store.named_graphs():
                if graph.value in BUILTINS or graph.value in self.entries or graph == ws.REGISTRY:
                    staged.extend(store.quads_for_pattern(None, None, None, graph))
            scope = set(map(NamedNode, self.entries)) | {NamedNode(g) for g in BUILTINS}
            classes = component_classes(staged, scope, ws.COMPONENT)
            for graph in new:
                rows = Dataset(staged.quads_for_pattern(None, None, None, graph))
                roots = {q.subject for q in rows if q.predicate == RDF_TYPE and q.object in classes}
                if roots and any(
                    not any(
                        staged.quads_for_pattern(
                            root,
                            n("authorDecision"),
                            NamedNode(graph.value + "/author-decision"),
                            graph,
                        )
                    )
                    for root in roots
                ):
                    raise ValueError(f"Missing publication review for {graph}")
                validate_graph(staged, graph, rows, ws.COMPONENT, roots)
        self.check_snapshot()
        for ref, raw in objects.items():
            ws.write_blob(workspace, raw)
        additions = []
        for graph in new:
            additions.extend(staged.quads_for_pattern(None, None, None, graph))
            additions.extend(bundle._registry(staged, graph))
        indexed = {
            q.object for q in store.quads_for_pattern(ws.REGISTRY, INDEXED, None, ws.REGISTRY)
        }
        absent = indexed - current
        self.unavailable = {g.value for g in absent}
        for graph in current - indexed:
            additions.append(Quad(ws.REGISTRY, INDEXED, graph, ws.REGISTRY))
        store.extend(additions)
        for q in list(store.quads_for_pattern(ws.REGISTRY, ABSENT, None, ws.REGISTRY)):
            if q.object not in absent:
                store.remove(q)
            else:
                absent.remove(q.object)
        store.extend(Quad(ws.REGISTRY, ABSENT, graph, ws.REGISTRY) for graph in absent)

    def prepare(self, store, workspace, roots, *, draft=None):
        """Collect only declared revision pins and the byte references in those graphs."""
        entries, files = {}, {}
        pending = list(roots)
        imports = ontology.ImportIndex(store)
        while pending:
            graph = pending.pop()
            iri = graph.value
            if iri in entries or iri in BUILTINS:
                continue
            if iri in self.unavailable and not (draft and draft[0] == graph):
                raise ValueError(f"Missing library revision {iri}")
            if draft and draft[0] == graph:
                _, kind, rows = draft
            else:
                kind_row = next(store.quads_for_pattern(graph, ws.KIND, None, ws.REGISTRY), None)
                if not kind_row or kind_row.object.value not in ws.KINDS:
                    raise ValueError(f"Missing shareable library dependency {iri}")
                kind = kind_row.object.value
                rows = Dataset(store.quads_for_pattern(None, None, None, graph))
            pending.extend(NamedNode(g) for g in _pins(rows, imports))
            if iri in self.entries:
                entry = self.entries[iri]
                if draft is None and ws.fingerprint(rows) != entry["digest"]:
                    raise ValueError(f"Library revision conflicts with incoming graph {iri}")
                entries[iri] = entry
                continue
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
            for ref in sorted(_refs(rows)):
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
                "digest": ws.fingerprint(rows),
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
            _atomic_file(self.manifest, _json({"format": 1, "revisions": []}))
        elif self.manifest.read_bytes() != self.snapshot:
            raise ValueError(f"Library changed during publication: {self.manifest}")
        created = []
        old_manifest = self.manifest.read_bytes()

        new_manifest = _json(
            {
                "format": 1,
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


def publication(library, store, workspace, quads, kind, **options):
    batch = []
    result = ws.publish(store, quads, kind, save=batch.extend, **options)
    graph = NamedNode(result["graph"])
    inline = result.get("review") or any(q.predicate == n("implements") for q in quads)
    if kind != "knowledge" or not inline:
        store.extend(batch)
        return result
    if batch:
        rows = Dataset(q for q in batch if q.graph_name == graph)
    elif store.contains_named_graph(graph):
        rows = Dataset(store.quads_for_pattern(None, None, None, graph))
    else:
        rows = quads
    if graph.value in library.unavailable:
        raise ValueError(
            f"Revision {graph.value} is absent from the current library; restore it or publish a new revision"
        )
    entries, files = library.prepare(store, workspace, [graph], draft=(graph, kind, rows))
    result["library_files"] = sorted(
        {MANIFEST, *(p for entry in entries.values() for p in _paths(entry))}
    )
    if not result.get("preview"):
        undo = library.commit(entries, files)
        try:
            store.extend(
                [*batch, *(Quad(ws.REGISTRY, INDEXED, NamedNode(g), ws.REGISTRY) for g in entries)]
            )
        except BaseException:
            if undo:
                undo()
            raise
    return result
