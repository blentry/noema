"""Author component definitions and register them through the public validation services."""

from importlib.resources import files
import json

from kernal.composition import pin
from kernal.registration import prepare_component, publish_component
from kernal.store import digest, encode

from . import vocabularies


def port(name, kind, direction, subject=None):
    result = {"type": vocabularies.TYPE + kind, "name": name, "direction": direction}
    if subject:
        result["subject"] = (
            subject if isinstance(subject, dict) else {"type": vocabularies.SUBJECT + subject}
        )
    return result


class Author:
    """One maintenance unit. File locations are used only to read immutable content."""

    def __init__(self, store, module, vocabulary_refs):
        self.store = store
        self.resources = files(module)
        self.vocabulary_refs = vocabulary_refs
        self.members = []

    def source(self, name):
        return self.store.blob(self.resources.joinpath(name).read_bytes())

    def checker(self, function, evidence="test", file="checks.py"):
        descriptor = {
            "kind": "python_checker",
            "source_ref": self.source(file),
            "function": function,
            "evidence_kind": evidence,
        }
        return "urn:noema:check:" + self.store.put(descriptor)

    def bound(self, source, function, *, modules=(), packages=None, parameters=None):
        binding = {"type": "python", "function": function}
        if modules:
            binding["modules"] = {name: self.source(name + ".py") for name in modules}
        if packages:
            binding["packages"] = dict(packages)
        result = {
            "kind": "bound",
            "id": "python",
            "binding": binding,
            "executor_digest": self.source(source),
        }
        if parameters:
            result["parameters"] = parameters
        return result

    def add(
        self,
        identifier,
        title,
        inputs,
        output,
        check,
        impl,
        categories,
        *,
        license="LicenseRef-Local",
        conversion=False,
    ):
        effects = {"data": ["read"], "bound": ["pure"], "composite": ["read"]}
        draft = {
            "schema": "noema.component/3",
            "id": identifier,
            "version": "1.0.0",
            "title": title,
            "summary": title,
            "interface": {"inputs": inputs, "outputs": [output]},
            "contract": {"pre": [], "post": [{"check_ref": check}]},
            "effects": effects[impl["kind"]],
            "license": license,
            "vocabulary_refs": self.vocabulary_refs,
            "status": "draft",
            "categories": ["urn:noema:category:" + c for c in categories],
            "realizations": [impl],
        }
        if conversion:
            draft["conversion"] = True
        draft["provenance"] = {
            "ref": self.store.put(
                {
                    "kind": "authored_definition",
                    "id": identifier,
                    "version": draft["version"],
                    "interface": draft["interface"],
                    "realization": impl,
                    "contract": draft["contract"],
                }
            )
        }
        component = prepare_component(self.store, draft)
        publish_component(self.store, component)
        self.members.append(component)
        return component

    def calculation(self, name, source, function, checker, modules=(), packages=None):
        return self.add(
            "ncap://local.noema/math/" + name,
            name.replace("_", " ").capitalize(),
            [port("request", name + "_request", "in")],
            port("report", name + "_report", "out"),
            self.checker(checker),
            self.bound(source, function, modules=modules, packages=packages),
            ["math"],
        )

    def cases(self, reference_checker, checker_file=None):
        shared = self.store.blob(reference_checker)
        ref = (
            self.store.put(
                {
                    "kind": "python_checker",
                    "source_ref": self.source(checker_file),
                    "function": "check",
                    "evidence_kind": "test",
                    "modules": {"reference": shared},
                }
            )
            if checker_file
            else shared
        )
        expected_checker = "urn:noema:check:" + ref
        by_id = {c["id"]: c for c in self.members}
        output = []
        for fixture in json.loads(self.resources.joinpath("cases.json").read_bytes()):
            component = by_id[fixture["component_id"]]
            inputs = {}
            for item in fixture["inputs"]:
                ref = self.source(item["path"])
                name = item["port"]["name"]
                inputs[name] = self.store.material(
                    ref,
                    item["port"],
                    item["media_type"],
                    component["vocabulary_refs"] if item["author_vocabulary"] else None,
                )
            reference = self.store.material(
                self.store.blob(encode(fixture["reference"])),
                port("reference", "qualification_reference", "out"),
                "application/json",
                self.vocabulary_refs,
            )
            goal = {
                "target": component["title"],
                "outputs": component["interface"]["outputs"],
                "acceptance": [
                    dict(c, evidence_kind=fixture["evidence_kind"], min_grade=2)
                    for c in component["contract"]["post"]
                ],
            }
            case = {
                "id": fixture["id"],
                "component_ref": digest(component),
                "realization_id": fixture["realization_id"],
                "target": fixture["target"],
                "axis": fixture["axis"],
                "material_refs": list(inputs.values()),
                "scope": {"values" if component.get("conversion") else "inputs": inputs},
                "checker_ref": expected_checker,
                "oracle_ref": reference,
                "goal": goal,
            }
            if "rejection" in fixture:
                case.update(expect="reject", rejection=fixture["rejection"])
            output.append(case)
        return output


def composition(children, edges):
    return {
        "kind": "composite",
        "id": "model",
        "children": [
            pin(component, name, component["realizations"][0]["id"]) for name, component in children
        ],
        "edges": [{"from": source, "to": target, "reason": "unify"} for source, target in edges],
    }
