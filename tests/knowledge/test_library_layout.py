"""Identity comes from published graph contents and pinned file bytes across directories."""

import json
from shutil import move
from tests.support.vocabulary import BASE, ProtocolCase, component, document


class LibraryLayoutTests(ProtocolCase):
    def test_move_package_and_revise_only_its_independent_reference(self):
        source_dir = self.base / "first"
        source_dir.mkdir()
        path = source_dir / "component.jsonld"
        path.write_text(json.dumps(component("measure")), encoding="utf-8")
        first = self.publish_input(file=str(self.base / "first/component.jsonld"), kind="knowledge")
        move(source_dir, self.base / "second")
        moved = self.publish_input(file=str(self.base / "second/component.jsonld"), kind="knowledge")
        self.assertEqual((first["graph"], first["digest"]), (moved["graph"], moved["digest"]))
        refs = []
        for version, value in [(1, b'{"expected":1}'), (2, b'{"expected":2}')]:
            ref = self.upload("oracle.json", value)
            graph = BASE + f"reference/v{version}"
            record = document(
                graph,
                f":case n:component :measure ; n:usesGraph <{first['graph']}> ; n:oracle [ n:source <urn:noema:blob:{ref}> ] .",
            )
            refs.append(self.publish(record))
            self.assertTrue(
                self.ask(graph, f":case n:oracle [ n:source <urn:noema:blob:{ref}> ] .")
            )
        self.assertNotEqual(refs[0]["digest"], refs[1]["digest"])
        cards = self.result("discover", output=BASE + "Report")["candidates"]
        self.assertEqual([c["graph"] for c in cards], [first["graph"]])
        self.assertEqual(
            self.publish_input(file=str(self.base / "second/component.jsonld"), kind="knowledge")["digest"],
            first["digest"],
        )
