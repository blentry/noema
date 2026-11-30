"""Versioned, offline vocabulary packages and scoped semantic lookup."""

from __future__ import annotations

from collections import defaultdict, deque
from copy import deepcopy
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
from importlib.resources import files
import json
import re
import sqlite3
from urllib.parse import quote

from rdflib import Graph, Namespace, RDF, RDFS, URIRef

from .contracts import validate
from .store import Problem, digest


_DEFAULT = object()
_SCHEMA = "noema.package/3"
_PACKAGE_ID = re.compile(r"^sha256:[0-9a-f]{64}$")
_IRIS = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:[^\s]+$")
_CONDITION = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:[^\s]+$")
_QUDT = Namespace("http://qudt.org/schema/qudt/")
_SKOS = Namespace("http://www.w3.org/2004/02/skos/core#")
_UNIT = Namespace("http://qudt.org/vocab/unit/")
_QUANTITY = Namespace("http://qudt.org/vocab/quantitykind/")
_IMPORT_RELATIONS = {
    _SKOS.broader,
    _SKOS.narrower,
    _SKOS.related,
    _SKOS.exactMatch,
    _SKOS.closeMatch,
    _SKOS.broadMatch,
    _SKOS.narrowMatch,
    _SKOS.relatedMatch,
    _QUDT.specializationOf,
    URIRef("http://www.w3.org/2002/07/owl#sameAs"),
    URIRef("http://www.w3.org/2002/07/owl#equivalentClass"),
}


def category_refs(store, categories, author_refs=None):
    if not categories:
        return []
    context = Context(store, None, author_refs) if author_refs else Context(store)
    refs = set()
    for category in categories:
        context.term(category, "category")
        refs.update(context.refs_for(category))
    return sorted(refs)


def category_matches(context, categories, requested):
    return bool(requested and set(requested) & context.category_ancestors(categories))


def _normal_label(value):
    return " ".join(value.casefold().split())


def _core(term):
    keys = (
        "id",
        "kind",
        "definition",
        "parents",
        "encoding",
        "code",
        "codes",
        "quantity_kinds",
        "dimension",
        "scale",
        "offset",
    )
    return {key: term[key] for key in keys if key in term}


def _package_id(package, ref):
    vocab = package.get("vocabulary", {})
    return package.get("id") or vocab.get("id") or "urn:noema:vocabulary:" + ref[7:27]


def _source_identity(source, selected):
    namespace = source["iri"] + "\n" + "\n".join(sorted(selected))
    suffix = digest(namespace)[7:31]
    release = re.search(r"(?<![0-9])v?(\d+)\.(\d+)\.(\d+)(?![0-9])", source["revision"])
    if release:
        version = ".".join(str(int(part)) for part in release.groups())
    else:
        version = "0.0." + str(int(digest(source["revision"])[7:14], 16))
    return "ncap://local.vocabulary/import-" + suffix, version


def _closure(store, refs):
    ordered = []
    active = set()
    visited = set()

    def visit(ref):
        if not isinstance(ref, str) or not _PACKAGE_ID.fullmatch(ref):
            raise Problem("reference_unavailable", f"Invalid vocabulary package reference {ref!r}")
        if ref in active:
            raise Problem("invalid_request", f"Vocabulary dependency cycle at {ref}")
        if ref in visited:
            return
        try:
            package = store.get(ref)
        except (OSError, ValueError, Problem):
            raise Problem(
                "reference_unavailable", f"Unavailable vocabulary package {ref}"
            ) from None
        if not isinstance(package, dict) or package.get("schema") != _SCHEMA:
            raise Problem("reference_unavailable", f"Reference {ref} is not a vocabulary package")
        active.add(ref)
        for child in package.get("dependencies", []):
            visit(child)
        active.remove(ref)
        visited.add(ref)
        ordered.append((ref, package))

    for ref in sorted(set(refs)):
        visit(ref)
    return ordered


def _term_documents(packages):
    by_id = defaultdict(list)
    mappings = []
    direct_refs = defaultdict(set)
    for package_ref, package in packages:
        vocabulary = package.get("vocabulary")
        if not vocabulary:
            continue
        for term in vocabulary["terms"]:
            by_id[term["id"]].append((package_ref, term))
            direct_refs[term["id"]].add(package_ref)
        mappings.extend((package_ref, mapping) for mapping in vocabulary.get("mappings", []))
    return by_id, mappings, direct_refs


def _resolved_meanings(by_id, identifier):
    choices = {}
    for package_ref, term in by_id.get(identifier, []):
        meaning_ref = digest(_core(term))
        choices.setdefault(meaning_ref, (package_ref, term))
    return list(choices.items())


def _validate_references(store, package, package_ref):
    validate("package", package)
    for dependency in package.get("dependencies", []):
        row = store.db.execute("SELECT 1 FROM vocabularies WHERE ref=?", (dependency,)).fetchone()
        if not row:
            raise Problem(
                "reference_unavailable",
                f"Vocabulary dependency {dependency} has not been registered",
            )
    known = [(ref, doc) for ref, doc in _closure(store, package.get("dependencies", []))]
    known.append((package_ref, package))
    by_id, mappings, _ = _term_documents(known)
    local = package.get("vocabulary", {}).get("terms", [])
    identifiers = [term["id"] for term in local]
    if len(set(identifiers)) != len(identifiers):
        raise Problem("version_conflict", "A vocabulary package defines a term more than once")

    for identifier, definitions in by_id.items():
        kinds = {term["kind"] for _, term in definitions}
        if len(kinds) > 1:
            raise Problem("interface_mismatch", f"{identifier} has conflicting semantic kinds")
        meanings = {digest(_core(term)) for _, term in definitions}
        if len(meanings) > 1:
            raise Problem(
                "version_conflict",
                f"{identifier} has conflicting meanings within one vocabulary scope",
            )
    taxonomy = {
        identifier: term.get("parents", [])
        for identifier, definitions in by_id.items()
        for _, term in definitions
        if term["kind"] == "category"
    }
    for child, parents in taxonomy.items():
        for parent in parents:
            if parent not in taxonomy:
                raise Problem(
                    "reference_unavailable", f"Unknown parent category {parent} of {child}"
                )
    try:
        tuple(TopologicalSorter(taxonomy).static_order())
    except CycleError as error:
        raise Problem("invalid_request", f"Category cycle: {error.args[1]}") from error
    for term in local:
        for related in term.get("quantity_kinds", []):
            if related not in by_id:
                raise Problem(
                    "reference_unavailable",
                    f"{term['id']} references unavailable quantity kind {related}",
                )
            if any(
                term_definition["kind"] != "quantity_kind" for _, term_definition in by_id[related]
            ):
                raise Problem(
                    "interface_mismatch",
                    f"{term['id']} references a non-quantity kind {related}",
                )
    refinements = defaultdict(list)
    disjoint_pairs = set()
    identity_pairs = set()
    for _, mapping in mappings:
        source, target = mapping["source"], mapping["target"]
        if source not in by_id or target not in by_id:
            raise Problem(
                "reference_unavailable",
                f"Vocabulary mapping references an unavailable term: {source} -> {target}",
            )
        left = by_id[source][0][1]["kind"]
        right = by_id[target][0][1]["kind"]
        if left != right:
            raise Problem(
                "interface_mismatch",
                f"Vocabulary mapping crosses semantic kinds: {source} -> {target}",
            )
        if mapping["relation"] == "refines":
            refinements[source].append(target)
        if mapping["relation"] == "disjoint":
            disjoint_pairs.add(frozenset((source, target)))
        if mapping["relation"] == "same":
            identity_pairs.add(frozenset((source, target)))
    if disjoint_pairs & identity_pairs:
        raise Problem("interface_mismatch", "A term pair cannot be both identical and disjoint")
    for start in list(refinements):
        pending = list(refinements[start])
        visited = set()
        while pending:
            item = pending.pop()
            if item == start:
                raise Problem("invalid_request", f"Refinement cycle includes {start}")
            if item in visited:
                continue
            visited.add(item)
            pending.extend(refinements[item])


def validate_package(store, package):
    """Validate a package and its closed term references, then return its content ref."""
    validate("package", package)
    if "source" in package:
        store.read(package["source"]["blob_ref"])
    package_ref = digest(package)
    _validate_references(store, package, package_ref)
    return package_ref


def index_vocabulary(store, package):
    """Publish immutable package contents and rebuild their local search rows."""
    package_ref = validate_package(store, package)
    if store.put(package) != package_ref:
        raise Problem("invalid_request", "Vocabulary package digest changed during validation")
    vocabulary = package.get("vocabulary")
    if not vocabulary:
        return package_ref
    package_id = _package_id(package, package_ref)
    version = package.get("version", "1.0.0")
    prior = store.db.execute(
        "SELECT ref FROM vocabularies WHERE vocabulary_id=? AND version=?",
        (package_id, version),
    ).fetchone()
    if prior and prior["ref"] != package_ref:
        raise Problem("version_conflict", f"{package_id}@{version} already exists")
    with store.transaction():
        store.db.execute("INSERT OR IGNORE INTO packages VALUES(?)", (package_ref,))
        store.db.execute(
            "INSERT OR IGNORE INTO vocabularies VALUES(?,?,?)",
            (package_ref, package_id, version),
        )
        for term in vocabulary["terms"]:
            meaning_ref = digest(_core(term))
            inserted = store.db.execute(
                "INSERT OR IGNORE INTO vocabulary_terms VALUES(?,?,?,?)",
                (package_ref, term["id"], term["kind"], meaning_ref),
            ).rowcount
            if not inserted:
                continue
            localized = {"en": [term["label"]]}
            for language, labels in term.get("aliases", {}).items():
                localized.setdefault(language, []).extend(labels)
            for language, labels in localized.items():
                for label in dict.fromkeys(labels):
                    normalized = _normal_label(label)
                    store.db.execute(
                        "INSERT OR IGNORE INTO vocabulary_labels VALUES(?,?,?,?,?,?)",
                        (package_ref, term["id"], meaning_ref, language, label, normalized),
                    )
                    store.db.execute(
                        "INSERT INTO vocabulary_words VALUES(?,?,?,?,?)",
                        (
                            package_ref,
                            term["id"],
                            meaning_ref,
                            language,
                            " ".join([label, term["definition"], term.get("example", "")]),
                        ),
                    )
    return package_ref


class Context:
    """Resolve identities and permitted mappings within one fixed package scope."""

    def __init__(self, store, snapshot=_DEFAULT, extra_refs=()):
        self.store = store
        refs = set(extra_refs)
        if snapshot is _DEFAULT:
            snapshot = store.snapshot()
        if snapshot is not None:
            manifest = store.get(snapshot)
            if not isinstance(manifest, dict) or manifest.get("kind") != "snapshot":
                raise Problem("invalid_request", "Expected a vocabulary snapshot reference")
            refs.update(manifest.get("vocabularies", []))
        self.snapshot = snapshot
        self.packages = _closure(store, refs)
        self.by_id, self.mappings, self._direct_refs = _term_documents(self.packages)
        self.category_parents = {}
        for _, package in self.packages:
            for term in package.get("vocabulary", {}).get("terms", []):
                if term["kind"] == "category":
                    self.category_parents.setdefault(term["id"], set()).update(
                        term.get("parents", [])
                    )
        self._unit_ids = defaultdict(set)
        for identifier, definitions in self.by_id.items():
            for _, term in definitions:
                if term["kind"] == "unit":
                    for code in [term["code"], *term.get("codes", [])]:
                        self._unit_ids[code].add(identifier)

    def term(self, identifier, kind=None):
        meanings = _resolved_meanings(self.by_id, identifier)
        if not meanings:
            raise Problem("reference_unavailable", f"Unknown semantic term {identifier}")
        definitions = [term for _, (_, term) in meanings]
        if len(meanings) > 1:
            raise Problem(
                "ambiguity", f"{identifier} has different meanings in this vocabulary scope"
            )
        term = definitions[0]
        if kind is not None and term["kind"] != kind:
            raise Problem(
                "interface_mismatch",
                f"{identifier} is {term['kind']}, expected {kind}",
            )
        return deepcopy(term)

    def category_ancestors(self, categories):
        ancestors = set()
        pending = list(categories)
        while pending:
            category = pending.pop()
            if category in ancestors:
                continue
            ancestors.add(category)
            pending.extend(self.category_parents.get(category, ()))
        return ancestors

    def meaning(self, identifier):
        term = self.term(identifier)
        return digest(_core(term))

    def refs_for(self, identifier):
        self.term(identifier)
        return set(self._direct_refs[identifier])

    def encoding(self, artifact_type):
        term = self.term(artifact_type, "artifact_type")
        encoding = term.get("encoding")
        if encoding not in {"json", "bytes"}:
            raise Problem("interface_mismatch", f"{artifact_type} has no supported encoding")
        return encoding

    def unit(self, code):
        identifiers = self._unit_ids.get(code, set())
        if not identifiers:
            raise Problem("reference_unavailable", f"Unknown UCUM unit code {code!r}")
        terms = {}
        for identifier in identifiers:
            terms.setdefault(self.meaning(identifier), identifier)
        if len(terms) != 1:
            raise Problem("ambiguity", f"UCUM unit code {code!r} has conflicting definitions")
        return self.term(next(iter(terms.values())), "unit")

    def _term_by_meaning(self, identifier, meaning_ref):
        for package_ref, term in self.by_id.get(identifier, []):
            if digest(_core(term)) == meaning_ref:
                return deepcopy(term)
        raise Problem("reference_unavailable", f"Unknown vocabulary meaning {meaning_ref}")

    def required_facts(self, source, target, kind):
        """List unresolved condition predicates on mappings between these terms."""
        required = []
        for _, mapping in self.mappings:
            if (
                mapping["source"] == source
                and mapping["target"] == target
                and self.term(source)["kind"] == kind
                and mapping["relation"] in {"same", "refines"}
            ):
                required.extend(mapping.get("requires", []))
        return list(
            {
                json.dumps(item, sort_keys=True, separators=(",", ":")): item for item in required
            }.values()
        )

    @classmethod
    def facts_for(cls, store, snapshot, extra_refs, source, target, kind):
        return cls(store, snapshot, extra_refs).required_facts(source, target, kind)

    def _conditions_met(self, mapping, facts):
        requirements = mapping.get("requires", [])
        if not requirements:
            return True
        normalized = {_condition_key(fact) for fact in facts}
        return all(_condition_key(requirement) in normalized for requirement in requirements)

    def _edges(self, kind, facts):
        for package_ref, mapping in self.mappings:
            if not self._conditions_met(mapping, facts):
                continue
            source = mapping["source"]
            target = mapping["target"]
            if self.term(source)["kind"] != self.term(target)["kind"]:
                continue
            if self.term(source)["kind"] != kind:
                continue
            relation = mapping["relation"]
            if relation == "same" or (
                relation == "refines" and kind in {"artifact_type", "subject_type"}
            ):
                yield package_ref, source, target, relation

    def witness(self, source, target, kind, *, facts=()):
        self.term(source, kind)
        self.term(target, kind)
        if source == target:
            return []
        edges = list(self._edges(kind, facts))
        adjacency = defaultdict(list)
        for package_ref, left, right, relation in edges:
            adjacency[left].append((package_ref, right, relation))
            if relation == "same":
                adjacency[right].append((package_ref, left, relation))

        def reachable(start):
            found = {start}
            pending = [start]
            while pending:
                current = pending.pop()
                for _, successor, _ in adjacency[current]:
                    if successor not in found:
                        found.add(successor)
                        pending.append(successor)
            return found

        source_scope = reachable(source)
        target_scope = reachable(target)
        for _, mapping in self.mappings:
            if mapping["relation"] != "disjoint" or not self._conditions_met(mapping, facts):
                continue
            left, right = mapping["source"], mapping["target"]
            if self.term(left)["kind"] != kind or self.term(right)["kind"] != kind:
                continue
            if (left in source_scope and right in target_scope) or (
                right in source_scope and left in target_scope
            ):
                return None

        queue = deque([(source, [])])
        visited = {source}
        while queue:
            current, path = queue.popleft()
            for package_ref, successor, relation in adjacency[current]:
                if successor in visited:
                    continue
                step = {
                    "package_ref": package_ref,
                    "source": current,
                    "target": successor,
                    "relation": relation,
                }
                candidate = [*path, step]
                if successor == target:
                    return candidate
                visited.add(successor)
                queue.append((successor, candidate))
        return None

    def relation(self, source, target, kind, *, facts=()):
        return self.witness(source, target, kind, facts=facts) is not None

    def sources_for(self, target, kind):
        self.term(target, kind)
        candidates = {
            identifier
            for identifier, definitions in self.by_id.items()
            if any(term["kind"] == kind for _, term in definitions)
        }
        return {source for source in candidates if self.relation(source, target, kind)}

    def candidate_sources(self, target, kind):
        """Return sources connected by any mapping before condition facts are applied."""
        self.term(target, kind)
        possible_facts = [
            requirement
            for _, mapping in self.mappings
            for requirement in mapping.get("requires", [])
        ]
        candidates = {
            identifier
            for identifier, definitions in self.by_id.items()
            if any(term["kind"] == kind for _, term in definitions)
        }
        return {
            source
            for source in candidates
            if source == target
            or self.witness(source, target, kind, facts=possible_facts) is not None
        }


def _condition_key(value):
    if isinstance(value, str):
        if not _CONDITION.fullmatch(value):
            return value
        return value
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _labels(graph, identifier):
    subject = URIRef(identifier)
    values = defaultdict(list)
    predicates = (RDFS.label, _SKOS.prefLabel, _SKOS.altLabel)
    for predicate in predicates:
        for value in graph.objects(subject, predicate):
            if not isinstance(value, str) or not str(value).strip():
                continue
            values[value.language or "en"].append(str(value).strip())
    return values


def _english_label(graph, identifier):
    labels = _labels(graph, identifier)
    choices = labels.get("en", [])
    if choices:
        return choices[0]
    symbol = next(iter(graph.objects(URIRef(identifier), _QUDT.symbol)), None)
    if symbol:
        return str(symbol)
    raise Problem("invalid_request", f"Imported term {identifier} has no English label")


def _definition(graph, identifier):
    subject = URIRef(identifier)
    predicates = (
        _QUDT.plainTextDescription,
        _SKOS.definition,
        RDFS.comment,
    )
    for predicate in predicates:
        values = graph.objects(subject, predicate)
        for value in values:
            if getattr(value, "language", None) in (None, "en") and str(value).strip():
                return " ".join(str(value).split())
    return f"See source definition for {identifier}."


def _fraction(value, default="0"):
    if value is None:
        return default
    try:
        return str(Fraction(str(value)))
    except (ValueError, ZeroDivisionError) as error:
        raise Problem(
            "invalid_request", f"Cannot use non-rational unit conversion {value}"
        ) from error


def _term_from_rdf(graph, source_id, source):
    subject = URIRef(source_id)
    types = set(graph.objects(subject, RDF.type))
    if _QUDT.QuantityKind in types:
        kind = "quantity_kind"
        dimension = next(iter(graph.objects(subject, _QUDT.hasDimensionVector)), None)
        if dimension is None:
            raise Problem("invalid_request", f"Quantity kind {source_id} has no dimension vector")
        term = {"dimension": str(dimension)}
    elif _QUDT.Unit in types or _QUDT.DerivedUnit in types:
        kind = "unit"
        codes = sorted({str(value) for value in graph.objects(subject, _QUDT.ucumCode)})
        if not codes:
            raise Problem("invalid_request", f"Unit {source_id} has no UCUM code")
        dimension = next(iter(graph.objects(subject, _QUDT.hasDimensionVector)), None)
        multiplier = next(iter(graph.objects(subject, _QUDT.conversionMultiplier)), None)
        offset = next(iter(graph.objects(subject, _QUDT.conversionOffset)), None)
        if dimension is None or multiplier is None:
            raise Problem(
                "invalid_request",
                f"Unit {source_id} has no supported linear or affine conversion definition",
            )
        term = {
            "code": codes[0],
            "codes": codes,
            "dimension": str(dimension),
            "scale": _fraction(multiplier),
            "offset": _fraction(offset),
            "quantity_kinds": sorted(
                str(value)
                for predicate in (_QUDT.hasQuantityKind, _QUDT.unitForQuantityKind)
                for value in graph.objects(subject, predicate)
            ),
        }
    elif _SKOS.Concept in types or any(graph.objects(subject, _SKOS.prefLabel)):
        kind = "concept"
        term = {}
    else:
        raise Problem("invalid_request", f"Unsupported RDF term type for {source_id}")

    labels = _labels(graph, source_id)
    aliases = {
        language: list(dict.fromkeys(values))
        for language, values in labels.items()
        if language != "en"
    }
    english = list(dict.fromkeys(labels.get("en", [])))
    term.update(
        id=(f"urn:noema:unit:{quote(term['code'], safe='')}" if kind == "unit" else source_id),
        kind=kind,
        label=_english_label(graph, source_id),
        definition=_definition(graph, source_id),
        source=source_id,
    )
    if len(english) > 1:
        aliases["en"] = english[1:]
    if aliases:
        term["aliases"] = aliases
    return term


def import_vocabulary(store, source):
    """Create a package from an already submitted, selected RDF vocabulary document."""
    if not isinstance(source, dict):
        raise Problem("invalid_request", "Expected RDF source metadata")
    required = {"blob_ref", "revision", "iri", "terms"}
    if not required <= source.keys():
        raise Problem("invalid_request", "RDF source requires blob_ref, revision, iri and terms")
    if not source["terms"] or len(source["terms"]) != len(set(source["terms"])):
        raise Problem("invalid_request", "RDF source terms must be nonempty and unique")
    for term_id in [source["iri"], *source["terms"]]:
        if not isinstance(term_id, str) or not _IRIS.fullmatch(term_id):
            raise Problem("invalid_request", f"Expected an absolute RDF identifier: {term_id!r}")
    raw = store.read(source["blob_ref"])
    try:
        raw.decode("utf-8")
    except UnicodeDecodeError as error:
        raise Problem("invalid_request", "RDF vocabulary sources must use UTF-8") from error
    graph = Graph()
    try:
        graph.parse(data=raw, format="turtle")
    except Exception as error:
        raise Problem("invalid_request", f"Cannot parse RDF vocabulary: {error}") from error

    selected = set(source["terms"])
    for external_id in tuple(selected):
        subject = URIRef(external_id)
        types = set(graph.objects(subject, RDF.type))
        if _QUDT.Unit in types or _QUDT.DerivedUnit in types:
            selected.update(
                str(value)
                for predicate in (_QUDT.hasQuantityKind, _QUDT.unitForQuantityKind)
                for value in graph.objects(subject, predicate)
            )

    external = {}
    definitions = []
    for external_id in sorted(selected):
        if (URIRef(external_id), None, None) not in graph:
            raise Problem("reference_unavailable", f"Selected RDF term is absent: {external_id}")
        term = _term_from_rdf(graph, external_id, source)
        external[external_id] = term
        definitions.append(term)

    mappings = []
    for predicate in sorted(_IMPORT_RELATIONS, key=str):
        for left, right in graph.subject_objects(predicate):
            left_id, right_id = str(left), str(right)
            if left_id not in external or right_id not in external or left_id == right_id:
                continue
            mappings.append(
                {
                    "source": external[left_id]["id"],
                    "target": external[right_id]["id"],
                    "relation": (
                        "refines"
                        if predicate == _QUDT.specializationOf
                        and external[left_id]["kind"] == "quantity_kind"
                        else "related"
                    ),
                    "basis": f"Imported RDF predicate {predicate}; retained with its declared semantics.",
                    "predicate": str(predicate),
                }
            )

    source_record = {
        "iri": source["iri"],
        "revision": source["revision"],
        "blob_ref": source["blob_ref"],
    }
    if source.get("license"):
        source_record["license"] = source["license"]
    source_record["terms"] = sorted(selected)
    package_id, package_version = _source_identity(source, selected)
    package = {
        "schema": _SCHEMA,
        "id": package_id,
        "version": package_version,
        "source": source_record,
        "vocabulary": {
            "prefixes": {str(prefix): str(namespace) for prefix, namespace in graph.namespaces()},
            "terms": definitions,
            "mappings": mappings,
        },
    }
    return package


def standard_package(store):
    """Return the pinned, small QUDT/UCUM vocabulary package bundled with kernal."""
    dataset = files("kernal").joinpath("datasets/semantic/qudt-selected.ttl").read_bytes()
    source = {
        "blob_ref": store.blob(dataset),
        "revision": "QUDT 3.5.4, commit 91870e1e281e5ce048e019eb5871832f2ee69f1d",
        "iri": "https://github.com/qudt/qudt-public-repo",
        "license": "CC-BY-4.0",
        "terms": [],
    }
    graph = Graph().parse(data=dataset, format="turtle")
    for subject in sorted(set(graph.subjects(RDF.type, _QUDT.QuantityKind)), key=str):
        source["terms"].append(str(subject))
    for subject in sorted(
        set(graph.subjects(RDF.type, _QUDT.Unit))
        | set(graph.subjects(RDF.type, _QUDT.DerivedUnit)),
        key=str,
    ):
        if any(graph.objects(subject, _QUDT.ucumCode)):
            source["terms"].append(str(subject))
    package = import_vocabulary(store, source)
    terms = package["vocabulary"]["terms"]
    for term in terms:
        if term["kind"] != "unit":
            continue
        if term["code"] == "Cel":
            term["quantity_kinds"] = sorted(
                set(term["quantity_kinds"])
                | {"http://qudt.org/vocab/quantitykind/TemperatureDifference"}
            )
        elif term["code"] == "m.s-2":
            term["codes"] = sorted(set(term["codes"]) | {"m/s2"})
        elif term["code"] == "mmol.kg-1":
            term["codes"] = sorted(set(term["codes"]) | {"mmol/kg"})
    return package


def _query_text(query):
    words = re.findall(r"[^\W_]+", query, flags=re.UNICODE)
    if not words:
        return None
    return " OR ".join('"' + word.replace('"', '""') + '"' for word in words)


def terms(store, payload, page_size):
    """Search a fixed vocabulary snapshot and return a stable, paged list of terms."""
    cursor = payload.get("cursor")
    if cursor:
        page = store.get(cursor)
        filters = {key: value for key, value in payload.items() if key != "cursor"}
        if (
            not isinstance(page, dict)
            or page.get("kind") != "vocabulary_page"
            or (filters and filters != page["filters"])
        ):
            raise ValueError("Cursor belongs to a different vocabulary query")
        payload = page["filters"]
        snapshot, package_refs, offset = page["snapshot"], page["package_refs"], page["offset"]
    else:
        snapshot = payload.get("registry_key")
        if snapshot is None:
            snapshot = store.snapshot()
        extra = set(payload.get("package_refs", []))
        if "package_ref" in payload:
            extra.add(payload["package_ref"])
        context = Context(store, snapshot, extra)
        package_refs, offset = [ref for ref, _ in context.packages], 0
    context = Context(store, None, package_refs)
    if "package_ref" in payload:
        selected = _closure(store, [payload["package_ref"]])
        allowed_packages = {ref for ref, _ in selected}
    else:
        allowed_packages = set(package_refs)

    query = payload.get("query", "")
    language = payload.get("language")
    wanted_kind = payload.get("kind")
    wanted_id = payload.get("id")
    candidates = {}
    if wanted_id is not None:
        for package_ref in allowed_packages:
            rows = store.db.execute(
                "SELECT id,kind,meaning_ref FROM vocabulary_terms WHERE package_ref=? AND id=?",
                (package_ref, wanted_id),
            )
            for row in rows:
                candidates.setdefault((row["id"], row["meaning_ref"]), {})[package_ref] = 0
    else:
        matching = {}
        if query:
            normalized = _normal_label(query)
            for row in store.db.execute(
                "SELECT package_ref,id,meaning_ref,language FROM vocabulary_labels "
                "WHERE normalized=? OR instr(normalized,?)>0",
                (normalized, normalized),
            ):
                if row["package_ref"] not in allowed_packages:
                    continue
                if language and not (
                    row["language"].casefold() == language.casefold()
                    or row["language"].split("-")[0].casefold() == language.split("-")[0].casefold()
                ):
                    continue
                rank = (
                    0
                    if store.db.execute(
                        "SELECT 1 FROM vocabulary_labels WHERE package_ref=? AND id=? "
                        "AND normalized=? LIMIT 1",
                        (row["package_ref"], row["id"], normalized),
                    ).fetchone()
                    else 3
                )
                matching.setdefault((row["id"], row["meaning_ref"]), {})[row["package_ref"]] = min(
                    rank,
                    matching.get((row["id"], row["meaning_ref"]), {}).get(row["package_ref"], rank),
                )
            fts_query = _query_text(query)
            if fts_query:
                try:
                    rows = store.db.execute(
                        "SELECT package_ref,id,meaning_ref,language FROM vocabulary_words "
                        "WHERE words MATCH ?",
                        (fts_query,),
                    )
                    for row in rows:
                        if row["package_ref"] not in allowed_packages:
                            continue
                        if language and not (
                            row["language"].casefold() == language.casefold()
                            or row["language"].split("-")[0].casefold()
                            == language.split("-")[0].casefold()
                        ):
                            continue
                        matching.setdefault((row["id"], row["meaning_ref"]), {}).setdefault(
                            row["package_ref"], 2
                        )
                except sqlite3.OperationalError:
                    pass
        else:
            for package_ref in allowed_packages:
                rows = store.db.execute(
                    "SELECT id,kind,meaning_ref FROM vocabulary_terms WHERE package_ref=?",
                    (package_ref,),
                )
                for row in rows:
                    matching.setdefault((row["id"], row["meaning_ref"]), {})[package_ref] = 5
        candidates = matching

    results = []
    for (identifier, meaning_ref), package_ranks in candidates.items():
        term = context._term_by_meaning(identifier, meaning_ref)
        if wanted_kind and term["kind"] != wanted_kind:
            continue
        packages_used = sorted(
            package_ref for package_ref in package_ranks if package_ref in allowed_packages
        )
        if not packages_used:
            continue
        labels = []
        for package_ref in package_ranks:
            if package_ref not in allowed_packages:
                continue
            row = store.db.execute(
                "SELECT label FROM vocabulary_labels WHERE package_ref=? AND id=? "
                "AND meaning_ref=? AND language=? ORDER BY label LIMIT 1",
                (package_ref, identifier, meaning_ref, language or "en"),
            ).fetchone()
            if row:
                labels.append(row["label"])
        shown_label = sorted(set(labels))[0] if labels else term["label"]
        rank = min(package_ranks.values())
        card = {
            "id": identifier,
            "kind": term["kind"],
            "label": shown_label,
            "definition": term["definition"],
            "meaning_ref": meaning_ref,
            "package_refs": packages_used,
            "match": "exact" if rank == 0 else ("text" if rank < 5 else "list"),
        }
        if "example" in term:
            card["example"] = term["example"]
        if "source" in term:
            card["source"] = term["source"]
        results.append((rank, identifier, meaning_ref, card))
    results.sort(key=lambda row: (row[0], row[1], row[2]))
    page = results[offset : offset + page_size]
    result = {
        "registry_key": snapshot,
        "terms": [row[3] for row in page],
    }
    if len(results) > offset + page_size:
        result["next_cursor"] = store.put(
            {
                "kind": "vocabulary_page",
                "filters": payload,
                "snapshot": snapshot,
                "package_refs": package_refs,
                "offset": offset + page_size,
            }
        )
    return result
