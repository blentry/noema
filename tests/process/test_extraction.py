"""Completed invocations become portable, explicitly bound components."""

from copy import deepcopy
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

from noema import api, components, transfer
from noema.ledger import Ledger
from noema.model import ContractError, FORMAT, canonical, digest


NUMBER = {"concept": "urn:test:Integer", "schema": {"type": "integer"}}


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.project = self.root / "source"
        self.project.mkdir()
        self.author = self.root / "author"
        self.author.mkdir()
        self.ledger = Ledger(self.project)

    def write_component(self, name, definition, files=None):
        directory = self.author / name
        directory.mkdir(exist_ok=True)
        for filename, content in (files or {}).items():
            path = directory / filename
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        (directory / "component.json").write_bytes(canonical(definition))
        return directory

    def definition(self, name, process, *, inputs=None, outputs=None, **extra):
        return {"format": FORMAT, "id": "urn:test:" + name, "version": "1",
                "title": name, "scope": "Explicit invocation extraction",
                "inputs": inputs or {"n": deepcopy(NUMBER)}, "process": process,
                "outputs": outputs or {"result": {**deepcopy(NUMBER),
                    "binding": {"step": process[-1]["id"], "pointer": "/result"}}},
                "claims": [], "dependencies": {}, **extra}

    def method(self, name="method"):
        return self.write_component(name, self.definition(name, [
            {"id": "compute", "op": "run", "effect": "pure",
             "driver": {"kind": "python", "source": "ops.py", "function": "compute"},
             "inputs": {"n": {"input": "n"}}, "output_contract": deepcopy(NUMBER)},
            {"id": "check", "op": "run", "effect": "pure",
             "driver": {"kind": "python", "source": "ops.py", "function": "check"},
             "inputs": {"n": {"input": "n"}, "value": {"step": "compute"}},
             "output_contract": {"schema": {"type": "boolean"}}},
        ], outputs={"result": {**deepcopy(NUMBER), "binding": {"step": "compute"}}},
            claims=[{"id": "double", "checks": ["check"],
                     "arguments": {"n": {"input": "n"}}}],
            delivery={"source": {"files": {"ops.py": "ops.py", "LICENSE": "LICENSE"},
                                 "entry": "ops.py", "license": "LICENSE"}}), {
            "ops.py": "def compute(inputs, parameters):\n return inputs['n'] * 2\n"
                      "def check(inputs, parameters):\n return inputs['value'] == inputs['n'] * 2\n",
            "LICENSE": "Test license for the original method\n"})

    def owner(self):
        return self.write_component("owner", self.definition("owner", [
            {"id": "method", "op": "call", "effect": "pure",
             "slot": {"contract": {"inputs": {"n": deepcopy(NUMBER)},
                                    "outputs": {"result": deepcopy(NUMBER)}, "effect": "pure",
                                    "claims": [{"id": "double", "checks": ["check"],
                                        "arguments": {"n": {"input": "n"}}}]}},
             "inputs": {"n": {"input": "n"}}},
        ]))

    def start_nested(self, *, conditional=False):
        selected, owner = self.method(), self.owner()
        root = self.definition("root", [{"id": "child", "op": "call", "effect": "pure",
            "component": "owner", "inputs": {"n": {"input": "n"}}}],
            dependencies={"owner": str(owner)})
        waiting = api.advance(str(self.project), request="start", definition=root, inputs={"n": 3}, detail=True)
        self.assertEqual(waiting["status"], "waiting", waiting)
        result = api.advance(str(self.project), request="select", action="resume", run=waiting["run"], detail=True,
            answers=[{"question": waiting["questions"][0]["id"], "value": str(selected),
                      "source": "urn:test:author", "basis": "Reviewed the integer doubling method",
                      "conditions": ["Only for the reviewed range"] if conditional else []}])
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["outputs"], {"result": 6})
        return result

    def test_extracts_completed_child_owner_and_runs_after_deleting_sources(self):
        original = self.start_nested()
        destination = self.root / "extracted"
        extracted = transfer.extract(self.ledger, run=original["run"], invocation="root/child",
                                     open_inputs=["n"], destination=destination)
        self.assertEqual(extracted["source_invocation"], "root/child")
        self.assertEqual(extracted["id"], "urn:test:owner")
        self.assertNotIn("default", extracted["definition"]["inputs"]["n"])
        self.assertNotIn("default_source", extracted["definition"]["inputs"]["n"])
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        trial = api.advance(str(receiver), request="trial", component=str(destination), inputs={"n": 8}, detail=True)
        self.assertEqual(trial["status"], "completed", trial)
        self.assertEqual(trial["outputs"], {"result": 16})
        self.assertTrue(trial["acceptance"]["accepted"], trial)
        self.assertEqual(trial["reused"], [])
        self.assertEqual(len(trial["work"]), 2)
        self.assertTrue(any(path.name == "LICENSE" for path in destination.rglob("LICENSE")))
        self.assertEqual(components.load(destination).revision, extracted["revision"])

    def test_root_freezes_nested_choices_and_reopens_only_an_exact_descendant_method(self):
        original = self.start_nested(conditional=True)
        fixed = self.root / "fixed"
        opened = self.root / "opened"
        transfer.extract(self.ledger, run=original["run"], open_inputs=["n"], destination=fixed)
        transfer.extract(self.ledger, run=original["run"], open_inputs=["n"],
                         open_methods=["child/method"], destination=opened)
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        trial = api.advance(str(receiver), request="fixed", component=str(fixed), inputs={"n": 5}, detail=True)
        self.assertEqual(trial["status"], "completed", trial)
        self.assertEqual(trial["outputs"], {"result": 10})
        self.assertEqual(trial["acceptance"]["status"], "conditional", trial)
        self.assertIn("Only for the reviewed range", trial["conditions"])
        waiting = api.advance(str(receiver), request="opened", component=str(opened), inputs={"n": 5}, detail=True)
        self.assertEqual(waiting["status"], "waiting", waiting)
        self.assertEqual(waiting["questions"][0]["detail"]["kind"], "method")
        self.assertEqual(waiting["questions"][0]["detail"]["step"], "root/child/method")
        self.assertEqual(waiting.get("work", []), [])

    def test_repeated_component_invocations_keep_the_selected_owners_actual_state(self):
        method = self.method()
        root = self.definition("twice", [
            {"id": "first", "op": "call", "effect": "pure", "component": "method",
             "inputs": {"n": {"input": "n"}}},
            {"id": "second", "op": "call", "effect": "pure", "component": "method",
             "inputs": {"n": {"literal": 7}}},
        ], dependencies={"method": str(method)})
        original = api.advance(str(self.project), request="twice", definition=root,
                               inputs={"n": 3}, detail=True)
        self.assertEqual(original["status"], "completed", original)
        for path, expected in (("root/first", 6), ("root/second", 14)):
            extracted = transfer.extract(self.ledger, run=original["run"], invocation=path)
            self.assertEqual(extracted["definition"]["inputs"]["n"]["default"], expected // 2)
            receiver = self.root / path.replace("/", "-")
            receiver.mkdir()
            trial = api.advance(str(receiver), request="trial", component=extracted["directory"], detail=True)
            self.assertEqual(trial["outputs"], {"result": expected}, trial)
            self.assertEqual(trial["reused"], [])
        for ambiguous in ("urn:test:method", "method", "root/first/check", "root/missing"):
            with self.subTest(invocation=ambiguous), self.assertRaises(ContractError):
                transfer.extract(self.ledger, run=original["run"], invocation=ambiguous)

    def test_uncompleted_owner_and_numeric_method_positions_are_rejected(self):
        owner = self.owner()
        waiting = api.advance(str(self.project), request="wait", component=str(owner),
                              inputs={"n": 1}, detail=True)
        self.assertEqual(waiting["status"], "waiting", waiting)
        with self.assertRaisesRegex(ContractError, "completed"):
            transfer.extract(self.ledger, run=waiting["run"])
        original = self.start_nested()
        for selection in ([0], ["missing"], ["child/method", "child/method"]):
            with self.subTest(methods=selection), self.assertRaises(ContractError):
                transfer.extract(self.ledger, run=original["run"], open_methods=selection)

    def test_reopening_a_previously_fixed_input_removes_its_source_and_observation_bytes(self):
        byte_contract = {"concept": "urn:test:Bytes", "schema": {"type": "object",
            "required": ["artifact"], "properties": {"artifact": {"type": "string"}}}}
        method = self.write_component("bytes", self.definition("bytes", [
            {"id": "reverse", "op": "run", "effect": "pure",
             "driver": {"kind": "python", "source": "reverse.py"}, "inputs": {"n": {"input": "n"}}},
        ], inputs={"n": byte_contract},
            outputs={"result": {**byte_contract, "binding": {"step": "reverse"}}}), {
            "reverse.py": "def run(inputs, parameters):\n return inputs['n'][::-1]\n"})
        (self.project / "sample.bin").write_bytes(b"original-observation")
        original = api.advance(str(self.project), request="bytes", component=str(method),
            inputs={"n": {"file": "sample.bin"}}, sources={"n": {"source": "urn:test:sample"}}, detail=True)
        fixed = self.root / "fixed"
        transfer.extract(self.ledger, run=original["run"], destination=fixed)
        recorded = api.advance(str(self.project), request="fixed", component=str(fixed), detail=True)
        self.assertEqual(recorded["status"], "completed", recorded)
        opened = self.root / "opened"
        result = transfer.extract(self.ledger, run=recorded["run"], open_inputs=["n"], destination=opened)
        self.assertNotIn("default", result["definition"]["inputs"]["n"])
        self.assertNotIn("default_source", result["definition"]["inputs"]["n"])
        self.assertNotIn(digest(b"original-observation"), components.load(opened).assets.values())
        self.assertFalse(any(path.is_file() and path.read_bytes() == b"original-observation"
                             for path in opened.rglob("*")))

    def test_selected_renamed_method_keeps_slot_interface_when_fixed_or_reopened(self):
        method = self.method()
        definition = components.load(method).definition
        definition["inputs"] = {"observed": definition["inputs"].pop("n")}
        definition["outputs"] = {"doubled": definition["outputs"].pop("result")}
        for step in definition["process"]:
            step["inputs"]["n"] = {"input": "observed"}
        definition["claims"][0]["arguments"]["n"] = {"input": "observed"}
        (method / "component.json").write_bytes(canonical(definition))
        owner = self.owner()
        waiting = api.advance(str(self.project), request="mapped", component=str(owner),
                              inputs={"n": 4}, detail=True)
        mapping = {"inputs": {"n": "observed"}, "outputs": {"result": "doubled"}}
        original = api.advance(str(self.project), request="choose-mapped", action="resume", run=waiting["run"],
            detail=True, answers=[{"question": waiting["questions"][0]["id"],
                "value": {"component": str(method), "mapping": mapping}, "source": "urn:test:author",
                "basis": "The explicitly named ports preserve the original check", "conditions": []}])
        self.assertEqual(original["status"], "completed", original)
        self.assertEqual(original["outputs"], {"result": 8})
        fixed = transfer.extract(self.ledger, run=original["run"], open_inputs=["n"],
                                 destination=self.root / "fixed")
        reopened = transfer.extract(self.ledger, run=original["run"], open_inputs=["n"],
            open_methods=["method"], destination=self.root / "opened")
        self.assertEqual(fixed["definition"]["process"][0]["mapping"], mapping)
        contract = reopened["definition"]["process"][0]["slot"]["contract"]
        self.assertEqual(set(contract["inputs"]), {"n"})
        self.assertEqual(set(contract["outputs"]), {"result"})
        self.assertEqual(contract["original"]["mapping"], mapping)
        bundle = self.root / "source-records"
        transfer.export_bundle(self.ledger, destination=bundle, runs=[original["run"]])
        mappings = deepcopy(self.ledger.frames(original["run"])["$program"]["mappings"])
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        imported = transfer.import_bundle(Ledger(receiver), bundle=bundle)
        self.assertFalse(imported["active_evidence"])
        self.assertEqual(imported["programs"][0]["program"]["mappings"], mappings)
        trial = api.advance(str(receiver), request="fixed", component=fixed["directory"],
                            inputs={"n": 6}, detail=True)
        self.assertEqual(trial["outputs"], {"result": 12}, trial)
        self.assertTrue(trial["acceptance"]["accepted"], trial)
        waiting = api.advance(str(receiver), request="open", component=reopened["directory"],
                              inputs={"n": 7}, detail=True)
        self.assertEqual(waiting["status"], "waiting", waiting)
        alias = fixed["definition"]["process"][0]["component"]
        selected = str(Path(fixed["directory"]) / fixed["definition"]["dependencies"][alias])
        result = api.advance(str(receiver), request="select-again", action="resume", run=waiting["run"],
            detail=True, answers=[{"question": waiting["questions"][0]["id"],
                "value": {"component": selected, "mapping": mapping}, "source": "urn:test:reviewer",
                "basis": "Reuse the preserved exact method and correspondence", "conditions": []}])
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["outputs"], {"result": 14})
        self.assertTrue(result["acceptance"]["accepted"], result)
        current = api.inspect(str(receiver), run=result["run"], current=True)["current"]
        self.assertTrue(current["integrity"]["ok"], current)

    def test_exact_control_path_distinguishes_repeated_local_step_names(self):
        self.write_component("control", self.definition("control", [
            {"id": "choose", "op": "switch", "value": {"input": "positive"},
             "cases": {label: [{"id": "compute", "op": "run", "effect": "pure",
                 "driver": {"kind": "python", "source": "ops.py"},
                 "inputs": {"n": {"input": "n"}}, "output_contract": deepcopy(NUMBER)}]
                 for label in ("true", "false")},
             "results": {"true": {"step": "compute"}, "false": {"step": "compute"}}},
        ], inputs={"n": deepcopy(NUMBER), "positive": {"concept": "urn:test:Choice", "schema": {"type": "boolean"}}},
            outputs={"result": {**deepcopy(NUMBER), "binding": {"step": "choose"}}}),
            {"ops.py": "def run(inputs, parameters):\n return inputs['n'] * 2\n"})
        original = api.advance(str(self.project), request="control", component=str(self.author / "control"),
                               inputs={"n": 3, "positive": True}, detail=True)
        self.assertEqual(original["outputs"], {"result": 6}, original)
        with self.assertRaisesRegex(ContractError, "Ambiguous"):
            transfer.extract(self.ledger, run=original["run"], open_methods=["compute"])
        opened = transfer.extract(self.ledger, run=original["run"], open_inputs=["positive"],
                                  open_methods=["choose/true/compute"])
        waiting = api.advance(str(self.project), request="selected-branch", component=opened["directory"],
                              inputs={"positive": True}, detail=True)
        self.assertEqual(waiting["status"], "waiting", waiting)
        fixed = api.advance(str(self.project), request="other-branch", component=opened["directory"],
                            inputs={"positive": False}, detail=True)
        self.assertEqual(fixed["status"], "completed", fixed)
        self.assertEqual(fixed["outputs"], {"result": 6})

    def test_all_descendant_dynamic_choices_are_fixed_in_the_extracted_root(self):
        method, inner = self.method(), self.owner()
        outer = self.definition("outer", [{"id": "outer-method", "op": "call", "effect": "pure",
            "slot": {"contract": {"inputs": {"n": deepcopy(NUMBER)},
                "outputs": {"result": deepcopy(NUMBER)}, "claims": [], "effect": "pure"}},
            "inputs": {"n": {"input": "n"}}}])
        first = api.advance(str(self.project), request="outer", definition=outer, inputs={"n": 3}, detail=True)
        second = api.advance(str(self.project), request="inner-choice", action="resume", run=first["run"],
            detail=True, answers=[{"question": first["questions"][0]["id"], "value": str(inner),
                "source": "urn:test:author", "basis": "Choose the composed method", "conditions": []}])
        self.assertEqual(second["status"], "waiting", second)
        final = api.advance(str(self.project), request="leaf-choice", action="resume", run=first["run"],
            detail=True, answers=[{"question": second["questions"][0]["id"], "value": str(method),
                "source": "urn:test:author", "basis": "Choose the checked leaf", "conditions": []}])
        self.assertEqual(final["outputs"], {"result": 6}, final)
        extracted = transfer.extract(self.ledger, run=final["run"], open_inputs=["n"],
                                     destination=self.root / "extracted")
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        trial = api.advance(str(receiver), request="trial", component=extracted["directory"],
                            inputs={"n": 9}, detail=True)
        self.assertEqual(trial["status"], "completed", trial)
        self.assertEqual(trial["outputs"], {"result": 18})
        self.assertTrue(trial["acceptance"]["accepted"], trial)
        self.assertEqual(trial["reused"], [])

    def test_local_cyclic_dependencies_remain_an_ordinary_portable_package(self):
        method = self.method()
        first = components.load(method).definition
        peer = deepcopy(first)
        peer["id"] = "urn:test:peer"
        peer["dependencies"] = {"original": "#" + first["id"]}
        first["dependencies"] = {"peer": "#" + peer["id"]}
        (method / "component.json").write_bytes(canonical({"format": FORMAT, "main": first["id"],
                                                          "components": [first, peer]}))
        original = api.advance(str(self.project), request="cyclic-package", component=str(method),
                               inputs={"n": 3}, detail=True)
        self.assertEqual(original["status"], "completed", original)
        extracted = transfer.extract(self.ledger, run=original["run"], open_inputs=["n"],
                                     destination=self.root / "extracted")
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        trial = api.advance(str(receiver), request="trial", component=extracted["directory"],
                            inputs={"n": 11}, detail=True)
        self.assertEqual(trial["status"], "completed", trial)
        self.assertEqual(trial["outputs"], {"result": 22})
        self.assertTrue(trial["acceptance"]["accepted"], trial)
        self.assertEqual(len(components.package(extracted["directory"])), 2)

    def test_pinned_original_method_responsibility_is_copied_without_the_source_library(self):
        method, owner = self.method(), self.owner()
        original_method = components.load(method)
        library = self.root / "library"
        components.publish(original_method, library)
        definition = components.load(owner).definition
        definition["process"][0]["slot"]["contract"]["original"] = {
            "id": original_method.id, "revision": original_method.revision}
        (owner / "component.json").write_bytes(canonical(definition))
        api.open_project(str(self.project), libraries=[str(library)])
        waiting = api.advance(str(self.project), request="original", component=str(owner), inputs={"n": 3}, detail=True)
        original = api.advance(str(self.project), request="select", action="resume", run=waiting["run"],
            detail=True, answers=[{"question": waiting["questions"][0]["id"], "value": str(method),
                "source": "urn:test:author", "basis": "Keep the original implementation", "conditions": []}])
        self.assertEqual(original["status"], "completed", original)
        extracted = transfer.extract(self.ledger, run=original["run"], open_inputs=["n"],
                                     destination=self.root / "extracted")
        shutil.rmtree(library)
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        trial = api.advance(str(receiver), request="trial", component=extracted["directory"],
                            inputs={"n": 12}, detail=True)
        self.assertEqual(trial["status"], "completed", trial)
        self.assertEqual(trial["outputs"], {"result": 24})
        self.assertTrue(trial["acceptance"]["accepted"], trial)

    def cyclic_method(self, *, double=False):
        source = self.method()
        leaf = components.load(source).definition
        leaf["id"] = "urn:test:cycle-b"
        leaf["process"][0]["id"] = "m"
        leaf["process"][0]["conditions"] = ["Only for the reviewed range"]
        leaf["process"][1]["inputs"]["value"] = {"step": "m"}
        leaf["outputs"]["result"]["binding"] = {"step": "m"}
        leaf["dependencies"] = {"back": "#urn:test:cycle-a"}
        names = ["right", "left"] if double else ["b"]
        root = self.definition("cycle-a", [
            {"id": name, "op": "call", "effect": "pure", "component": "peer",
             "inputs": {"n": {"input": "n"}}} for name in names],
            outputs={name: {**deepcopy(NUMBER), "binding": {"step": name, "pointer": "/result"}}
                     for name in names}, dependencies={"peer": "#" + leaf["id"]})
        package = self.write_component("cycle", {"format": FORMAT, "main": root["id"],
            "components": [root, leaf]}, {"ops.py": (source / "ops.py").read_text(),
                                         "LICENSE": (source / "LICENSE").read_text()})
        replacement = self.definition("replacement", [deepcopy(leaf["process"][0])],
            outputs={"result": {**deepcopy(NUMBER), "binding": {"step": "m"}}})
        prepared = self.write_component("replacement", replacement,
                                         {"ops.py": (source / "ops.py").read_text()})
        replacement_path = self.root / "replacement"
        shutil.copytree(prepared, replacement_path)
        recorded = api.advance(str(self.project), request="cycle", component=str(package),
                               inputs={"n": 3}, detail=True)
        self.assertEqual(recorded["status"], "completed", recorded)
        return recorded, replacement_path

    def test_cyclic_cross_component_path_reopens_the_method_after_source_deletion(self):
        recorded, replacement = self.cyclic_method()
        destination = self.root / "extracted"
        extracted = transfer.extract(self.ledger, run=recorded["run"], open_inputs=["n"],
                                     open_methods=["b/m"], destination=destination)
        self.assertEqual(extracted["id"], "urn:test:cycle-a")
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        waiting = api.advance(str(receiver), request="reopen", component=str(destination),
                              inputs={"n": 5}, detail=True)
        self.assertEqual(waiting["status"], "waiting", waiting)
        self.assertEqual(waiting["questions"][0]["detail"]["step"], "root/b/m")
        result = api.advance(str(receiver), request="answer", action="resume", run=waiting["run"], detail=True,
            answers=[{"question": waiting["questions"][0]["id"], "value": str(replacement),
                      "source": "urn:test:author", "basis": "Preserve the original pure program",
                      "conditions": []}])
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["outputs"], {"b": 10})
        self.assertEqual(result["acceptance"]["status"], "conditional", result)
        self.assertIn("Only for the reviewed range", result["conditions"])
        current = api.inspect(str(receiver), run=result["run"], current=True)["current"]
        self.assertTrue(current["integrity"]["ok"], current)

    def test_only_one_of_two_calls_into_a_cycle_is_reopened(self):
        recorded, replacement = self.cyclic_method(double=True)
        extracted = transfer.extract(self.ledger, run=recorded["run"], open_inputs=["n"],
            open_methods=["left/m"], destination=self.root / "extracted")
        baseline_directories = {document.parent
            for document in Path(extracted["directory"]).rglob("component*.json")
            if components.load(document).definition.get("components")}
        self.assertEqual(len(baseline_directories), 1)
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        receiver = self.root / "receiver"
        receiver.mkdir()
        waiting = api.advance(str(receiver), request="only-left", component=extracted["directory"],
                              inputs={"n": 5}, detail=True)
        self.assertEqual(waiting["status"], "waiting", waiting)
        self.assertEqual(waiting["questions"][0]["detail"]["step"], "root/left/m")
        frames = Ledger(receiver).frames(waiting["run"])
        self.assertTrue(frames["root/right"]["completed"])
        self.assertEqual(frames["root/right"]["outputs"], {"result": 10})
        self.assertFalse(frames["root/left"].get("completed", False))
        result = api.advance(str(receiver), request="answer-left", action="resume", run=waiting["run"], detail=True,
            answers=[{"question": waiting["questions"][0]["id"], "value": str(replacement),
                      "source": "urn:test:author", "basis": "Use the exact method only for the left call",
                      "conditions": []}])
        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["outputs"], {"right": 10, "left": 10})
        self.assertEqual(result["acceptance"]["status"], "conditional", result)
        self.assertEqual(len(Ledger(receiver).questions(result["run"], pending_only=False)), 1)

    def test_finite_self_recursive_paths_leave_unselected_recursive_calls_fixed(self):
        source = (
            "def compute(inputs, parameters):\n return inputs['n'] * 2\n"
            "def check(inputs, parameters):\n return inputs['value'] == inputs['n'] * 2\n"
            "def positive(inputs, parameters):\n return inputs['n'] > 0\n"
            "def decrease(inputs, parameters):\n return inputs['n'] - 1\n")
        compute = {"id": "m", "op": "run", "effect": "pure",
            "driver": {"kind": "python", "source": "ops.py", "function": "compute"},
            "inputs": {"n": {"input": "n"}}, "output_contract": deepcopy(NUMBER)}
        definition = self.definition("recursive", [compute,
            {"id": "check", "op": "run", "effect": "pure",
             "driver": {"kind": "python", "source": "ops.py", "function": "check"},
             "inputs": {"n": {"input": "n"}, "value": {"step": "m"}},
             "output_contract": {"schema": {"type": "boolean"}}},
            {"id": "positive", "op": "run", "effect": "pure",
             "driver": {"kind": "python", "source": "ops.py", "function": "positive"},
             "inputs": {"n": {"input": "n"}}, "output_contract": {"schema": {"type": "boolean"}}},
            {"id": "choose", "op": "switch", "value": {"step": "positive"},
             "cases": {"true": [
                 {"id": "decrease", "op": "run", "effect": "pure",
                  "driver": {"kind": "python", "source": "ops.py", "function": "decrease"},
                  "inputs": {"n": {"input": "n"}}, "output_contract": deepcopy(NUMBER)},
                 {"id": "again", "op": "call", "effect": "pure", "component": "self",
                  "inputs": {"n": {"step": "decrease"}}}], "false": []},
             "results": {"true": {"step": "again", "pointer": "/result"}, "false": {"step": "m"}}}],
            outputs={"result": {**deepcopy(NUMBER), "binding": {"step": "choose"}}},
            claims=[{"id": "double", "checks": ["check"], "arguments": {"n": {"input": "n"}}}])
        package = self.write_component("recursive", definition, {"ops.py": source})
        wrapper = self.write_component("replacement", self.definition("replacement", [deepcopy(compute)],
            outputs={"result": {**deepcopy(NUMBER), "binding": {"step": "m"}}}), {"ops.py": source})
        replacement = self.root / "replacement"
        shutil.copytree(wrapper, replacement)
        recorded = api.advance(str(self.project), request="recursive", component=str(package),
                               inputs={"n": 3}, detail=True)
        self.assertEqual(recorded["status"], "completed", recorded)
        extracted = {}
        for depth in (1, 2):
            path = "choose/true/again/" * depth + "m"
            extracted[depth] = transfer.extract(self.ledger, run=recorded["run"], open_inputs=["n"],
                open_methods=[path], destination=self.root / f"depth-{depth}")
        shutil.rmtree(self.author)
        shutil.rmtree(self.project)
        for depth, selected in extracted.items():
            with self.subTest(depth=depth):
                receiver = self.root / f"receiver-{depth}"
                receiver.mkdir()
                waiting = api.advance(str(receiver), request="reopen", component=selected["directory"],
                                      inputs={"n": depth + 1}, detail=True)
                self.assertEqual(waiting["status"], "waiting", waiting)
                self.assertEqual(waiting["questions"][0]["detail"]["step"],
                                 "root/" + "choose/true/again/" * depth + "m")
                result = api.advance(str(receiver), request="answer", action="resume", run=waiting["run"], detail=True,
                    answers=[{"question": waiting["questions"][0]["id"], "value": str(replacement),
                              "source": "urn:test:author", "basis": "Use the exact calculation at the selected depth",
                              "conditions": []}])
                self.assertEqual(result["status"], "completed", result)
                self.assertEqual(result["outputs"], {"result": 0})
                self.assertTrue(result["acceptance"]["accepted"], result)
                self.assertEqual(len(Ledger(receiver).questions(result["run"], pending_only=False)), 1)
                current = api.inspect(str(receiver), run=result["run"], current=True)["current"]
                self.assertTrue(current["integrity"]["ok"], current)
                shallower = api.advance(str(receiver), request="shallower", component=selected["directory"],
                                        inputs={"n": 0}, detail=True)
                self.assertEqual(shallower["status"], "completed", shallower)
                self.assertEqual(shallower["outputs"], {"result": 0})


if __name__ == "__main__":
    unittest.main()
