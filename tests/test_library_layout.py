"""Directory moves and independent reference edits preserve published component identity."""

from contextlib import contextmanager
from importlib import invalidate_caches
from importlib.resources import files
from pathlib import Path
from shutil import copytree, ignore_patterns
from tempfile import TemporaryDirectory
import json
import sys
import unittest

from kernal import semantics
from kernal.discovery import discover
from kernal.python_binding import call
from kernal.registration import register_package
from kernal.store import Store, digest
from kernal.vocabulary import standard_package
from kernal_library import vocabularies
from kernal_library.authoring import Author
from kernal_library.integer_solver import definitions


class LibraryLayoutTests(unittest.TestCase):
    @contextmanager
    def directory(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            sys.path.insert(0, folder)
            try:
                yield root
            finally:
                sys.path.remove(folder)
                for name in ("first_location", "second_location"):
                    sys.modules.pop(name, None)

    def import_unit(self, root, location, workspace):
        invalidate_caches()
        store = Store(root / workspace)
        self.addCleanup(store.close)
        standards = register_package(store, standard_package(store))
        vocab = register_package(store, vocabularies.domain_package(dependencies=[standards]))
        refs = sorted([standards, vocab])
        author = Author(store, location, refs)
        definitions.define(author)
        (component,) = author.members
        with semantics.use(store, store.snapshot(), refs):
            cases = author.cases(files("kernal_library").joinpath("reference.py").read_bytes())
            package = register_package(
                store,
                {
                    "schema": "noema.package/3",
                    "id": "urn:project:solver-test",
                    "version": "1.0.0",
                    "pins": [
                        {
                            "id": component["id"],
                            "version": component["version"],
                            "digest": digest(component),
                        }
                    ],
                    "cases": cases,
                },
            )
        with semantics.use(store, store.snapshot(), refs):
            result = discover(
                store,
                "search",
                {"query": "solve integer", "category": "urn:noema:category:math"},
                3,
            )
        implementation = component["realizations"][0]
        inputs = store.get(cases[0]["material_refs"][0])
        value = call(
            store,
            implementation["executor_digest"],
            implementation["binding"]["function"],
            {"request": store.get(inputs["blob_ref"])},
            {},
            implementation["binding"],
        )
        return result["cards"], digest(component), package, value

    def test_move_and_independently_edit_reference(self):
        with self.directory() as root:
            first = root / "first_location"
            copytree(files(definitions.__package__), first, ignore=ignore_patterns("__pycache__"))
            original = self.import_unit(root, first.name, "original")
            second = root / "second_location"
            first.rename(second)
            moved = self.import_unit(root, second.name, "moved")
            self.assertEqual(moved, original)
            cases = second / "cases.json"
            content = json.loads(cases.read_bytes())
            content[0]["reference"]["expected"]["report"]["values"] = ["42"]
            cases.write_text(json.dumps(content))
            _, component, package, result = self.import_unit(root, second.name, "edited-reference")
            self.assertEqual(component, moved[1])
            self.assertNotEqual(package, moved[2])
            self.assertEqual(result, moved[3])
            source = second / "equation.py"
            source.write_text(source.read_text() + "\n# Track this source revision.\n")
            changed = self.import_unit(root, second.name, "edited-implementation")
            self.assertNotEqual(changed[1], component)
