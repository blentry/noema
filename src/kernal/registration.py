"""Validate and register component and package definitions from any author."""

from copy import deepcopy

from . import qualification_scope, semantics
from .contracts import validate
from .eligibility import claim_key, typed_material
from .composition import validate_component
from .store import Problem, encode, publication_target
from .vocabulary import category_refs


def validate_cases(store, package):
    cases = package.get("cases", [])
    pins = {p["digest"] for p in package.get("pins", [])}
    used = set()
    for case in cases:
        validate("package", case, "case")
        if case["id"] in used:
            raise Problem("invalid_request", f"Duplicate case {case['id']}")
        used.add(case["id"])
        ref = case["component_ref"]
        if ref not in pins:
            raise Problem("invalid_request", f"{case['id']}: target is outside package pins")
        component = store.get(ref)
        if store.component_ref(component["id"], component["version"]) != ref:
            raise Problem("reference_unavailable", f"{case['id']}: target is not published")
        if not any(r["id"] == case["realization_id"] for r in component["realizations"]):
            raise Problem("invalid_request", f"{case['id']}: unknown realization")
        claims = {claim_key(c) for c in case["goal"]["acceptance"]}
        declared = {claim_key(c) for c in component["contract"]["post"]}
        if not claims or claims - declared:
            raise Problem(
                "invalid_request", f"{case['id']}: test claims must be declared by its target"
            )
        store.read(case["checker_ref"].removeprefix("urn:noema:check:"))
        oracle = typed_material(store, case["oracle_ref"])
        store.read(oracle["blob_ref"])
        inputs = {}
        for material_ref in case["material_refs"]:
            descriptor = typed_material(store, material_ref)
            store.read(descriptor["blob_ref"])
            name = descriptor["port"]["name"]
            if name in inputs:
                raise Problem("ambiguity", f"{case['id']}: repeated test input {name}")
            inputs[name] = material_ref
        qualification_scope.validate_scope(
            store, case["scope"], (p["name"] for p in component["interface"]["inputs"])
        )
        if not qualification_scope.contains(store, case["scope"], {"inputs": inputs}):
            raise Problem("invalid_request", f"{case['id']}: test material outside declared scope")
        kinds = {c["evidence_kind"] for c in case["goal"]["acceptance"]}
        if case["axis"] == "validation":
            if kinds != {"empirical"}:
                raise Problem("invalid_request", "Reality validation requires empirical evidence")
            reference = store.get(oracle["blob_ref"])
            if (
                not isinstance(reference, dict)
                or not {"measurement_ref", "uncertainty_ref"} <= reference.keys()
            ):
                raise Problem(
                    "invalid_request",
                    "Validation requires independent measurement and uncertainty references",
                )
            for key in ("measurement_ref", "uncertainty_ref"):
                store.read(reference[key])


def check_sources(store, component):
    from .python_binding import checker_entry, validate_sources

    store.read(component["provenance"]["ref"])
    for pred in (*component["contract"]["pre"], *component["contract"]["post"]):
        check_ref = pred["check_ref"]
        if check_ref.startswith("urn:noema:check:sha256:"):
            checker_entry(store, check_ref.removeprefix("urn:noema:check:"))
    for realization in component["realizations"]:
        if realization["kind"] == "data":
            store.read(realization["blob_ref"])
        if realization["kind"] == "bound":
            validate_sources(store, realization)


def check_categories(store, component):
    from .vocabulary import Context

    categories = component.get("categories", ())
    if categories:
        context = Context(store, None, component.get("vocabulary_refs", []))
        for category in categories:
            context.term(category, "category")


def prepare_component(store, draft):

    if draft["status"] != "draft":
        raise ValueError("Expected a project draft")
    component = deepcopy(draft)
    author_refs = component.get("vocabulary_refs", [])
    with semantics.use(store, store.snapshot(), author_refs):
        component["vocabulary_refs"] = sorted(
            set(semantics.pin_ports(semantics.component_ports(component), author_refs))
            | set(category_refs(store, component.get("categories", []), author_refs))
        )
        validate_component(component, store.catalog())
        check_sources(store, component)
    component["status"] = "published"
    for realization in component["realizations"]:
        realization["checked_by"] = [
            store.put(
                {
                    "kind": "publication_check",
                    "definition_ref": publication_target(component, realization),
                    "verdict": "pass",
                    "scope": "typed interface, contract composition and source availability",
                }
            )
        ]
    return component


def publish_component(store, component):

    with semantics.use(store, store.snapshot(), component.get("vocabulary_refs", [])):
        validate_component(component, store.catalog())
    if component["status"] != "published":
        raise ValueError("New library definitions must have status published")
    ref = store.put(component)
    component_id, version = component["id"], component["version"]
    with store.transaction():
        prior = store.status(component_id, version)
        if prior:
            if store.component_ref(component_id, version) != ref or prior != "published":
                raise Problem("version_conflict", f"{component_id}@{version} already exists")
            return ref
        check_sources(store, component)
        for realization in component["realizations"]:
            target = publication_target(component, realization)
            for ref_check in realization["checked_by"]:
                check = store.get(ref_check)
                if not isinstance(check, dict) or (
                    check.get("kind"),
                    check.get("verdict"),
                    check.get("definition_ref"),
                ) != ("publication_check", "pass", target):
                    raise Problem(
                        "guarantee_shortfall",
                        "Publication record does not cover this realization",
                    )
        check_categories(store, component)
        store.db.execute(
            "INSERT INTO components VALUES(?,?,?,?)",
            (component_id, version, ref, "published"),
        )
        store.db.executemany(
            "INSERT INTO component_categories(category,ref) VALUES(?,?)",
            ((category, ref) for category in component.get("categories", [])),
        )
        text = " ".join(
            [
                component["title"],
                component["summary"],
                component_id,
                *component.get("categories", []),
                *component.get("aliases", []),
                *(p["type"] for p in component["interface"]["outputs"]),
            ]
        )
        store.db.execute("INSERT INTO component_words(ref,words) VALUES(?,?)", (ref, text))
        interface = component["interface"]
        store.db.execute(
            "INSERT INTO component_index VALUES(?,?,?,?,?)",
            (
                ref,
                version,
                any(r["kind"] == "composite" for r in component["realizations"]),
                encode(interface["inputs"]).decode(),
                encode(interface["outputs"]).decode(),
            ),
        )
        store.db.executemany(
            "INSERT INTO output_index VALUES(?,?)",
            ((t, ref) for t in {p["type"] for p in interface["outputs"]}),
        )
    return ref


def register_package(store, package):
    """Register the complete pinned package atomically, including all its vocabulary and methods."""
    validate("package", package)
    with store.transaction():
        validate_cases(store, package)
        if "vocabulary" in package:
            from .vocabulary import index_vocabulary

            index_vocabulary(store, package)
        for pin in package.get("pins", []):
            if store.component_ref(pin["id"], pin["version"]) != pin["digest"] or store.status(
                pin["id"], pin["version"]
            ) not in ("published", "deprecated"):
                raise ValueError("Unavailable package pin")
        for dependency in package.get("dependencies", []):
            if not store.db.execute("SELECT 1 FROM packages WHERE ref=?", (dependency,)).fetchone():
                raise Problem(
                    "reference_unavailable",
                    f"Unavailable Package dependency {dependency}",
                )
        for method in package.get("methods", []):
            method_ref = store.put(method)
            previous = store.db.execute(
                "SELECT ref FROM methods WHERE id=?", (method["id"],)
            ).fetchone()
            if previous and previous["ref"] != method_ref:
                raise Problem(
                    "version_conflict", f"Different rule already registered as {method['id']}"
                )
            store.db.execute(
                "INSERT OR IGNORE INTO methods VALUES(?,?)", (method["id"], method_ref)
            )
        ref = store.put(package)
        store.db.execute("INSERT OR IGNORE INTO packages VALUES(?)", (ref,))
        return ref
