"""Offline HermiT class classification and named-individual realization.

classify(raw_store, graph_names) considers only the named graphs supplied. Load
needed ontology modules into the store first and include their IRIs explicitly.
An unresolved owl:imports produces an unknown result. For example, disjointness
of BFO process and continuant requires urn:noema:ontology:bfo:2020 in scope.

result_ref is both the result IRI and its named graph. evidence_graph contains
the asserted premises, reasoning_graph the inferred class and type assertions.
Unknown attempts are recorded separately so a later call can retry. An empty
graph list checks the empty ontology. HermiT cannot interpret rdf:JSON as a
logical data-property value. JSON-valued annotations are outside the logical
axioms. SHACL constraints are evaluated by the separate validation step.
"""

from __future__ import annotations

from hashlib import sha256
from importlib.metadata import distribution, version
from itertools import permutations
import json
import math
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from pyoxigraph import (
    BlankNode,
    CanonicalizationAlgorithm,
    Dataset,
    Literal,
    NamedNode,
    Quad,
    Store,
)

from . import ontology
from .rdf import NOEMA, RDF_TYPE as _RDF_TYPE

_ANNOTATION = NamedNode("http://www.w3.org/2002/07/owl#AnnotationProperty")
_GOAL = NamedNode(NOEMA + "Goal")
_REVISES = NamedNode(NOEMA + "revises")
_SUBCLASS = NamedNode("http://www.w3.org/2000/01/rdf-schema#subClassOf")
_EQUIVALENT = NamedNode("http://www.w3.org/2002/07/owl#equivalentClass")
OWL_IMPORTS = ontology.OWL_IMPORTS
CACHE_GRAPH = NamedNode("urn:noema:graph:reasoning-cache")
CACHE_STATUS = NamedNode(NOEMA + "reasoningStatus")
CACHE_REASONER = NamedNode(NOEMA + "reasoner")
_COUNT = NamedNode(NOEMA + "inferredCount")
_OUTPUT = NamedNode(NOEMA + "inferenceDigest")
DEFAULT_TIMEOUT_SECONDS = 90

_DIST = distribution("owlready2")
_HERMIT = Path(_DIST.locate_file("owlready2/hermit"))
_JAR = _HERMIT / "HermiT.jar"
with ZipFile(_JAR) as _archive:
    _manifest = _archive.read("META-INF/MANIFEST.MF").decode("utf-8")
_HERMIT_VERSION = re.search(r"(?m)^Implementation-Version: ([^\r\n]+)", _manifest)[1]
REASONER_VERSION = f"HermiT {_HERMIT_VERSION} (Owlready2 {_DIST.version})"


def _engine_digest():
    # Owlready2 ships patched CLI/realization classes ahead of the original JAR.
    digest = sha256(
        f"noema.hermit-class-types/5\0{REASONER_VERSION}\0{version('pyoxigraph')}".encode()
    )
    for path in [_JAR, *sorted(_HERMIT.rglob("*.class"))]:
        digest.update(str(path.relative_to(_HERMIT)).encode() + b"\0")
        digest.update(sha256(path.read_bytes()).digest())
    return digest.hexdigest()


_ENGINE_DIGEST = _engine_digest()
_SATISFIABLE = "http://www.w3.org/2002/07/owl#Thing is satisfiable."
_INCONSISTENT = (
    'Exception in thread "main" org.semanticweb.owlapi.reasoner.'
    "InconsistentOntologyException: Inconsistent ontology"
)
_AXIOM = re.compile(r"(Type|SubClassOf|EquivalentClasses)\( (<[^<>\s]+>(?: <[^<>\s]+>)+) \)")


def _digest(data):
    return "sha256:" + sha256(data).hexdigest()


def _selected_graphs(graph_names):
    if isinstance(graph_names, (str, NamedNode)):
        graph_names = (graph_names,)
    names = {name.value if isinstance(name, NamedNode) else name for name in graph_names}
    return [NamedNode(name) for name in sorted(names)]


def _input(dataset, graphs):
    facts = Dataset()
    modules = {NamedNode(m["graph"]): m for m in ontology.modules()}
    index = ontology.ImportIndex(dataset, graphs)
    errors = list(index.errors)
    for graph in graphs:
        if not dataset.contains_named_graph(graph):
            errors.append(("missing_graph", graph.value))
            continue
        if graph in modules:
            ontology.verify_graph(dataset, modules[graph])
        for q in dataset.quads_for_pattern(None, None, None, graph):
            facts.add(q)
            if q.predicate == OWL_IMPORTS:
                owners = index.resolve(q.object)
                if not owners:
                    errors.append(("unresolved_import", str(q.object)))
                elif len(owners) > 1:
                    errors.append(("ambiguous_ontology", f"{q.object}: {', '.join(owners)}"))
    # Two different source documents with the same header/version cannot be
    # merged into one OWL ontology even if no third graph imports that header.
    for name, owners in index.owners.items():
        if len(owners) > 1:
            errors.append(("ambiguous_ontology", f"{name}: {', '.join(sorted(owners))}"))
    pins = [modules[g]["sha256"] for g in graphs if g in modules]
    return facts, pins, min(errors) if errors else None


def _run_hermit(path, timeout):
    command = [
        "java",
        "-Xmx1024m",
        "-cp",
        os.pathsep.join(map(str, (_HERMIT, _JAR))),
        "org.semanticweb.HermiT.cli.CommandLine",
        "-k",
        "-c",
        "-I",
        path.as_uri(),
    ]
    try:
        process = subprocess.run(command, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "unknown", ("timeout", f"HermiT exceeded {timeout:g} seconds")
    except OSError as error:
        return "unknown", ("reasoner_unavailable", str(error))
    stderr = process.stderr.decode("utf-8", errors="replace").strip()
    if process.returncode == 1 and _INCONSISTENT in stderr.splitlines():
        return "inconsistent", set()
    lines = process.stdout.decode("utf-8").splitlines()
    # The HermiT CLI also reports some OWL parser failures on stderr with exit code 0.
    if process.returncode or not lines or lines[0] != _SATISFIABLE or "Exception" in stderr:
        return "unknown", ("reasoner_error", stderr[:2400] or f"HermiT exit {process.returncode}")
    inferred = set()
    for line in filter(None, lines[1:]):
        match = _AXIOM.fullmatch(line)
        if match is None:
            return "unknown", ("reasoner_output", line[:240])
        kind, values = match.groups()
        nodes = [NamedNode(value[1:-1]) for value in values.split()]
        if kind == "EquivalentClasses":
            inferred.update(
                Quad(left, _EQUIVALENT, right) for left, right in permutations(nodes, 2)
            )
        else:
            left, right = nodes
            inferred.add(Quad(left, _RDF_TYPE if kind == "Type" else _SUBCLASS, right))
    return "consistent", inferred


def _serial(rows):
    return "".join(sorted(str(q) + " .\n" for q in rows)).encode()


def _rename(q, terms):
    return Quad(terms.get(q.subject, q.subject), q.predicate, terms.get(q.object, q.object))


def _logical(premises):
    """Canonicalize the OWL document after resolving imports and before running Java."""
    annotations = {
        q.subject for q in premises if q.predicate == _RDF_TYPE and q.object == _ANNOTATION
    }
    goals = {q.subject for q in premises if q.predicate == _RDF_TYPE and q.object == _GOAL}
    # Preserve every assertion for properties with any other declared use, including
    # owl:onProperty and list operands. Never project an OWL/RDF syntax predicate.
    annotations = {
        p
        for p in annotations
        if isinstance(p, NamedNode) and not p.value.startswith("http://www.w3.org/")
    }
    for q in premises:
        annotations.discard(q.object)
        if q.predicate != _RDF_TYPE or q.object != _ANNOTATION:
            annotations.discard(q.subject)

    # Alpha-rename only isolated goal identifiers. Preserve all axioms, including
    # revision edges. A goal used as an object, property or class is not private.
    aliases = {}
    if len(goals) == 1:
        (goal,) = goals
        aliases[goal] = NamedNode(CACHE_GRAPH.value + ":goal")
        prior = {q.object for q in premises if q.subject == goal and q.predicate == _REVISES}
        if len(prior) == 1 and goal not in prior:
            aliases[prior.pop()] = NamedNode(CACHE_GRAPH.value + ":prior")
        for q in premises:
            if q.subject != goal:
                aliases.pop(q.subject, None)
            if q.subject != goal or q.predicate != _REVISES or q.object == goal:
                aliases.pop(q.object, None)
            aliases.pop(q.predicate, None)
            if isinstance(q.object, Literal):
                aliases.pop(q.object.datatype, None)
        aliases = {
            k: v
            for k, v in aliases.items()
            if isinstance(k, NamedNode) and not k.value.startswith(("http://www.w3.org/", NOEMA))
        }
        reserved = set(aliases.values())
        if any({q.subject, q.predicate, q.object} & reserved for q in premises):
            aliases.clear()
    logical = Dataset(
        _rename(q, aliases)
        for q in premises
        if q.predicate != OWL_IMPORTS
        and not (q.predicate in annotations and isinstance(q.object, Literal))
    )
    logical.canonicalize(CanonicalizationAlgorithm.RDFC_1_0)
    return logical, {v: k for k, v in aliases.items()}


def _infer(store, key, logical, document, timeout):
    cache = NamedNode(CACHE_GRAPH.value + ":" + key[7:])
    cached = next(store.quads_for_pattern(cache, CACHE_STATUS, None, CACHE_GRAPH), None)
    if cached:
        inferred = {
            Quad(q.subject, q.predicate, q.object)
            for q in store.quads_for_pattern(None, None, None, cache)
        }
        if Quad(cache, _OUTPUT, Literal(_digest(_serial(inferred))), CACHE_GRAPH) in store:
            return cached.object.value.removeprefix(NOEMA), inferred, True
        store.remove_graph(cache)
        for q in list(store.quads_for_pattern(cache, None, None, CACHE_GRAPH)):
            store.remove(q)
    with TemporaryDirectory(prefix="noema-hermit-") as directory:
        path = Path(directory) / "closure.nt"
        path.write_bytes(document)
        status, outcome = _run_hermit(path, timeout)
    if status == "unknown":
        return status, outcome, False
    inferred = {q for q in outcome if q not in logical}
    store.extend(
        [
            Quad(cache, CACHE_STATUS, NamedNode(NOEMA + status), CACHE_GRAPH),
            Quad(cache, _OUTPUT, Literal(_digest(_serial(inferred))), CACHE_GRAPH),
            *(Quad(q.subject, q.predicate, q.object, cache) for q in inferred),
        ]
    )
    return status, inferred, False


def classify(
    store: Store, graph_names=(), timeout_seconds=DEFAULT_TIMEOUT_SECONDS, *, diagnostics=False
):
    """Classify the supplied graph closure and store its verdict and evidence as RDF."""
    if (
        isinstance(timeout_seconds, bool)
        or not isinstance(timeout_seconds, (int, float))
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise ValueError("timeout_seconds must be finite and positive")
    graphs = _selected_graphs(graph_names)
    if hasattr(store, "dataset"):
        # The workspace entry point includes its installed semantic modules.
        graphs = _selected_graphs(ontology.scope(store.dataset, graphs))
        store = store.dataset
    facts, pins, error = _input(store, graphs)
    facts.canonicalize(CanonicalizationAlgorithm.RDFC_1_0)
    scope = json.dumps([graph.value for graph in graphs], separators=(",", ":")).encode()
    digest = _digest(scope + b"\0" + _serial(facts))
    record = _digest("\0".join((digest, *pins, _ENGINE_DIGEST)).encode())
    root = NamedNode("urn:noema:graph:reasoning-result:" + record[7:])
    evidence = NamedNode("urn:noema:graph:premises:" + digest[7:])
    graph = NamedNode("urn:noema:graph:reasoning:" + record[7:])
    cached = next(store.quads_for_pattern(root, CACHE_STATUS, None, root), None)
    if cached is not None and not error:
        assertions = (
            Quad(q.subject, q.predicate, q.object)
            for q in store.quads_for_pattern(None, None, None, graph)
        )
        if (
            not store.contains_named_graph(evidence)
            or not store.contains_named_graph(graph)
            or Quad(root, _OUTPUT, Literal(_digest(_serial(assertions))), root) not in store
        ):
            raise ValueError(f"Incomplete or changed classification evidence for {root.value}")
    hit = cached is not None and not error
    if cached is None or error:
        premises = {Quad(q.subject, q.predicate, q.object) for q in facts}
        logical, restore = _logical(premises)
        document = _serial(logical)
        key = _digest("\0".join((_digest(document), *pins, _ENGINE_DIGEST)).encode())
        if error:
            status, outcome = "unknown", error
        else:
            status, outcome, hit = _infer(store, key, logical, document, timeout_seconds)
        if status == "unknown":
            reason, detail = outcome
            attempt = _digest(json.dumps([reason, detail, timeout_seconds]).encode())
            root = NamedNode(root.value + "/attempt/" + attempt[7:])
            inferred = set()
        else:
            inferred = {_rename(q, restore) for q in outcome}
        quads = [
            Quad(root, _RDF_TYPE, NamedNode(NOEMA + "ReasoningResult"), root),
            Quad(root, CACHE_STATUS, NamedNode(NOEMA + status), root),
            Quad(root, _COUNT, Literal(len(inferred)), root),
            Quad(root, CACHE_REASONER, Literal(REASONER_VERSION), root),
            Quad(root, NamedNode(NOEMA + "inputDigest"), Literal(digest), root),
            Quad(root, NamedNode(NOEMA + "cacheKey"), Literal(key), root),
            Quad(
                root, NamedNode(NOEMA + "reasonerDigest"), Literal("sha256:" + _ENGINE_DIGEST), root
            ),
            Quad(root, NamedNode(NOEMA + "evidenceGraph"), evidence, root),
        ]
        if status == "unknown":
            quads.extend(
                [
                    Quad(root, NamedNode(NOEMA + "reason"), Literal(reason), root),
                    Quad(root, NamedNode(NOEMA + "detail"), Literal(detail), root),
                    Quad(root, NamedNode(NOEMA + "timeoutSeconds"), Literal(timeout_seconds), root),
                ]
            )
        else:
            quads.append(Quad(root, NamedNode(NOEMA + "reasoningGraph"), graph, root))
            quads.append(Quad(root, _OUTPUT, Literal(_digest(_serial(inferred))), root))
            if not inferred:
                store.add_graph(graph)
        if not premises:
            store.add_graph(evidence)
        quads.extend(Quad(root, NamedNode(NOEMA + "usesGraph"), source, root) for source in graphs)

        def scoped(term):
            # Canonical labels repeat across documents. Keep evidence blank nodes graph-local.
            return BlankNode("e" + digest[7:] + term.value) if isinstance(term, BlankNode) else term

        quads.extend(
            Quad(scoped(q.subject), q.predicate, scoped(q.object), evidence) for q in premises
        )
        quads.extend(Quad(q.subject, q.predicate, q.object, graph) for q in inferred)
        store.extend(quads)
        store.flush()
    metadata = {q.predicate: q.object for q in store.quads_for_pattern(root, None, None, root)}
    result = {
        "kind": "reasoning_result",
        "input_digest": digest,
        "cache_key": metadata[NamedNode(NOEMA + "cacheKey")].value,
        "reasoner": metadata[CACHE_REASONER].value,
        "status": metadata[CACHE_STATUS].value.removeprefix(NOEMA),
        "inferred_count": int(metadata[_COUNT].value),
        "result_ref": root.value,
        "evidence_graph": evidence.value,
        "source_graphs": [g.value for g in graphs],
    }
    if diagnostics:
        result["cache_hit"] = hit
    if result["status"] == "unknown":
        result["reason"] = metadata[NamedNode(NOEMA + "reason")].value
        result["detail"] = metadata[NamedNode(NOEMA + "detail")].value
    else:
        result["reasoning_graph"] = graph.value
    return result
