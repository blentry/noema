"""Definitions and content-addressed source material for the installed scientific library."""

from __future__ import annotations

from hashlib import sha256
from importlib.resources import files
import platform
from importlib.metadata import version

from ..contracts import validate
from ..planner import pin
from ..store import digest, encode, publication_target
from . import control, operations, statistics, vocabularies


PREFIX = "ncap://local.noema/"
CHECKS = {
    "cartpole": "urn:noema:check:control.cartpole",
    "line_follower": "urn:noema:check:control.line_follower",
    "misra1a": "urn:noema:check:statistics.misra1a_reference",
}


def _port(name, kind, direction, subject=None):
    port = {"type": vocabularies.TYPE + kind, "name": name, "direction": direction}
    if subject is not None:
        if subject == "nist.Misra1a":
            port["subject"] = {"resource": vocabularies.RESOURCE + "nist-misra1a"}
        else:
            port["subject"] = {"type": vocabularies.SUBJECT + subject}
    return port


def _edge(source, target):
    return {"from": source, "to": target, "reason": "unify"}


def definitions(vocabulary_refs):
    """Return definitions in dependency order and the exact bytes referenced by them."""
    blobs = {}
    components = []

    def blob(data):
        ref = "sha256:" + sha256(data).hexdigest()
        blobs[ref] = data
        return ref

    library = files("kernal")
    catalog_source = blob(library.joinpath("science/catalog.py").read_bytes())

    def manifest(operation, modules, packages):
        sources = {
            module: blob(library.joinpath(module + ".py").read_bytes())
            for module in ("science/operations", *modules)
        }
        return blob(
            encode(
                {
                    "operation": operation,
                    "sources": sources,
                    "environment": {p: version(p) for p in packages},
                    "python": platform.python_version(),
                }
            )
        )

    def component(
        domain, name, title, inputs, outputs, check, impl, effects, license="LicenseRef-Local"
    ):
        identifier = PREFIX + domain + "/" + name
        postcondition = {"check_ref": check}
        definition = {
            "schema": "noema.component/2",
            "id": identifier,
            "version": "1.0.0",
            "title": title,
            "summary": title,
            "interface": {"inputs": inputs, "outputs": outputs},
            "contract": {"pre": [], "post": [postcondition]},
            "effects": effects,
            "license": license,
            "provenance": {"ref": catalog_source},
            "vocabulary_refs": list(vocabulary_refs),
            "status": "published",
        }
        # This record concerns the installed source and definition; use-specific
        # numerical checks run again for every new set of inputs.
        publication = {
            "kind": "publication_check",
            "verdict": "pass",
            "definition_ref": publication_target(definition, impl),
            "subject": identifier,
            "scope": "bundled component definition",
            "published_interface": definition["interface"],
            "declared_checker": postcondition,
            "realization": impl,
            "authoring_source": catalog_source,
        }
        definition["realizations"] = [dict(impl, checked_by=[blob(encode(publication))])]
        components.append(definition)
        return definition

    def data(
        domain, name, title, output, content, media_type, revision, license="LicenseRef-Local"
    ):
        return component(
            domain,
            name,
            title,
            [],
            [output],
            "urn:noema:check:material.present",
            {
                "kind": "data",
                "id": "data",
                "blob_ref": blob(content),
                "media_type": media_type,
                "source_revision": revision,
            },
            ["read"],
            license,
        )

    def bound(domain, name, title, inputs, output, check, modules, packages, *, executor=None):
        return component(
            domain,
            name,
            title,
            inputs,
            [output],
            check,
            {
                "kind": "bound",
                "id": "python",
                "binding": {"builtin": executor or name},
                "executor_digest": manifest(executor or name, modules, packages),
            },
            ["exec"],
        )

    def composite(domain, name, title, inputs, output, check, children, edges):
        return component(
            domain,
            name,
            title,
            inputs,
            [output],
            check,
            {
                "kind": "composite",
                "id": "model",
                "children": [
                    pin(child, key, child["realizations"][0]["id"]) for key, child in children
                ],
                "edges": [_edge(a, b) for a, b in edges],
            },
            ["read", "exec"],
        )

    calibration = _port("calibration", "sensor_calibration", "in")
    sensor = bound(
        "mechatronics",
        "calibrate_sensor",
        "Read the feedback observation direction",
        [calibration],
        _port("sensor", "sensor_direction", "out"),
        "urn:noema:check:control.sensor_direction",
        [],
        [],
    )
    for subject, model in control.MODELS.items():
        label = "inverted pendulum" if subject == "cartpole" else "line-following vehicle"
        plant = data(
            "mechatronics",
            subject + "_plant",
            "Plant and controller for the " + label,
            _port("model", "feedback_model", "out", subject),
            encode(model),
            "application/json",
            "fixed model equations v1",
        )
        rollout = bound(
            "mechatronics",
            subject + "_rollout",
            "Integrate the " + label + " feedback model",
            [
                _port("model", "feedback_model", "in", subject),
                _port("sensor", "sensor_direction", "in"),
            ],
            _port("trace", "trajectory", "out", subject),
            "urn:noema:check:control.integrated",
            ["science/control"],
            ["scipy", "numpy"],
            executor="rollout",
        )
        output = _port("report", subject + "_report", "out", subject)
        summary = bound(
            "mechatronics",
            subject + "_summary",
            "Measure the " + label + " response",
            [_port("trace", "trajectory", "in", subject)],
            output,
            CHECKS[subject],
            ["science/control"],
            ["numpy"],
        )
        composite(
            "mechatronics",
            subject,
            "Simulate and evaluate the " + label,
            [calibration],
            output,
            CHECKS[subject],
            [("plant", plant), ("sensor", sensor), ("simulate", rollout), ("measure", summary)],
            [
                ("plant.model", "simulate.model"),
                ("$in.calibration", "sensor.calibration"),
                ("sensor.sensor", "simulate.sensor"),
                ("simulate.trace", "measure.trace"),
                ("measure.report", "$out.report"),
            ],
        )

    observations = data(
        "statistics",
        "misra1a_data",
        "NIST Misra1a pressure and volume observations",
        _port("observations", "nist_strd_data_file", "out", "nist.Misra1a"),
        files("kernal").joinpath("datasets/Misra1a.dat").read_bytes(),
        "text/plain",
        statistics.MISRA_DATA_DIGEST,
        license="NOASSERTION",
    )
    output = _port("report", "nonlinear_fit_report", "out", "nist.Misra1a")
    fit = bound(
        "statistics",
        "misra1a_fit",
        "Fit the Misra1a exponential adsorption curve",
        [_port("observations", "nist_strd_data_file", "in", "nist.Misra1a")],
        output,
        CHECKS["misra1a"],
        ["science/statistics"],
        ["scipy", "numpy"],
    )
    composite(
        "statistics",
        "misra1a",
        "Reproduce the NIST Misra1a reference",
        [],
        output,
        CHECKS["misra1a"],
        [("data", observations), ("fit", fit)],
        [("data.observations", "fit.observations"), ("fit.report", "$out.report")],
    )

    dependencies = {
        "solve_integer": (["equation"], ["sympy"]),
        "verify_function": (["int_function"], ["cvc5"]),
        "synthesize_function": (["int_function"], ["cvc5"]),
        "fit_affine": (["affine_estimation", "quantity_math"], []),
        "residual_feasibility": (["affine_estimation", "quantity_math"], ["cvc5"]),
        "evaluate_observations": (["empirical", "quantity_math"], []),
    }
    for name in operations.CALCULATIONS:
        modules, packages = dependencies.get(name, (["quantity_math"], []))
        title = name.replace("_", " ").capitalize()
        bound(
            "math",
            name,
            title,
            [_port("request", name + "_request", "in")],
            _port("report", name + "_report", "out"),
            "urn:noema:check:math." + name,
            modules,
            packages,
        )
    from .transforms import transform_definitions

    components.extend(transform_definitions(blob, vocabulary_refs))
    return components, blobs


def seed(store):
    """Install the bundled packages into a newly initialized workspace."""
    from ..vocabulary import register_package, standard_package

    standards = register_package(store, standard_package(store))
    science_terms = vocabularies.domain_package(dependencies=[standards])
    science_vocabulary = register_package(store, science_terms)
    vocabulary_refs = [standards, science_vocabulary]
    components, blobs = definitions(vocabulary_refs)
    for raw in blobs.values():
        store.blob(raw)
    catalog = store.catalog()
    by_domain = {}
    for component in components:
        store.publish(component)
        catalog[component["id"], component["version"]] = component
        by_domain.setdefault(component["id"].split("/")[-2], []).append(component)

    methods = []
    for subject in control.MODELS:
        root = catalog[(PREFIX + "mechatronics/" + subject, "1.0.0")]
        subgoals = []
        for child_ref in root["realizations"][0]["children"]:
            child = catalog[child_ref["id"], child_ref["version"]]
            check = child["contract"]["post"][0]
            evidence = (
                "simulation"
                if check["check_ref"].startswith("urn:noema:check:control.")
                else "test"
            )
            subgoals.append(
                {
                    "order": "seq",
                    "goal": {
                        "target": child["title"],
                        "outputs": child["interface"]["outputs"],
                        "acceptance": [dict(check, evidence_kind=evidence, min_grade=2)],
                    },
                }
            )
        method = {
            "schema": "noema.method/1",
            "id": PREFIX + "mechatronics/method/" + subject,
            "goal_pattern": {
                "outputs": root["interface"]["outputs"],
                "acceptance": [
                    {"check_ref": CHECKS[subject], "min_grade": 2, "evidence_kind": "simulation"}
                ],
            },
            "subgoals": subgoals,
            "strategy": "Search from the required report to the trajectory and its inputs.",
        }
        validate("method", method)
        methods.append(method)
        store.db.execute(
            "INSERT OR IGNORE INTO methods VALUES(?,?)", (method["id"], store.put(method))
        )

    for domain, members in by_domain.items():
        check = members[-1]["contract"]["post"][0]["check_ref"]
        package = {
            "schema": "noema.package/2",
            "dependencies": vocabulary_refs,
            "pins": [
                {"id": c["id"], "version": c["version"], "digest": digest(c)} for c in members
            ],
            "set_test": {
                "check_ref": check,
                "min_grade": 2,
                "evidence_kind": "simulation" if domain == "mechatronics" else "test",
            },
            "created_at": "2026-11-24T00:00:00Z",
        }
        if domain == "mechatronics":
            package["methods"] = methods
        validate("package", package)
        store.db.execute("INSERT OR IGNORE INTO packages VALUES(?)", (store.put(package),))
