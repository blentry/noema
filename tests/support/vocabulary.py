"""Small native publications used by the public protocol tests."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pyoxigraph import NamedNode, RdfFormat, Store

from noema.api import dispatch
from noema.rdf import NOEMA


BASE = "urn:test:protocol:"
PREFIXES = {
    "": BASE,
    "n": NOEMA,
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "owl": "http://www.w3.org/2002/07/owl#",
    "prov": "http://www.w3.org/ns/prov#",
    "skos": "http://www.w3.org/2004/02/skos/core#",
}


def document(graph, triples):
    prefixes = "".join(f"@prefix {p}: <{iri}> .\n" for p, iri in PREFIXES.items())
    db = Store()
    db.load(input=prefixes + triples, format=RdfFormat.TURTLE, to_graph=NamedNode(graph))
    return json.loads(db.dump(format=RdfFormat.JSON_LD))


def component(name, *, provides=":Report", properties="", states=None, version="1"):
    root = f":{name}"
    entry = f":{name}-entry-{version}"
    facts = f"""{root} a n:Component ; n:version "{version}" ; n:entry {entry} ;
        n:scope :bench ; n:claim {root}-claim ; n:provides {provides} .
        {root}-claim n:scope :bench ; n:statement "Deliver the specified output for {name}" ;
            n:verificationMethod "Compare fixture outputs" .
    """
    return document(
        BASE + name + "/v" + version,
        facts + properties + (states if states is not None else f"{entry} a n:Final ."),
    )


DECISION = {
    "author": "urn:test:fixture-author",
    "choice": "create",
    "reason": "Exercise the specified contribution",
    "boundary": "Synthetic test inputs",
    "evidence_limits": "Fixture only",
}


def reviewed_publish(db, quads, kind):
    from noema.graph_workspace import publish

    preview = publish(db, quads, kind, preview=True)
    return publish(db, quads, kind, review=preview.get("review"), decision=DECISION)


class ProtocolCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.workspace = self.base / "workspace"

    def request(self, action, **parameters):
        return dispatch(self.workspace, {"project_root": str(self.base), "action": action, **parameters})

    def result(self, action, **parameters):
        reply = self.request(action, **parameters)
        self.assertEqual(reply["action"], action, reply)
        self.assertNotIn("error", reply, reply)
        return reply["result"]

    def checked(self, *, goal, **parameters):
        proposal = self.result("propose", goal=goal, **parameters)
        if proposal["status"] != "proposed":
            return proposal
        (candidate,) = proposal["candidates"]
        return self.result("check-plan", goal=goal, candidate=candidate["calls"], **parameters)

    def publish(self, doc, kind="knowledge", **options):
        return self.publish_input(kind=kind, document=doc, **options)

    def publish_input(self, *, kind, **options):
        if kind == "knowledge" and not options.get("preview") and "review" not in options:
            preview = self.result("publish", kind=kind, **{**options, "preview": True})
            if preview.get("review"):
                options["review"] = preview["review"]
                options.setdefault("decision", DECISION)
        return self.result("publish", kind=kind, **options)

    def goal(self, properties="n:requires :Report", *, name="goal"):
        return self.publish(
            document(BASE + name, f":{name}-root a n:Goal ; {properties} ."), "goal"
        )["graph"]

    def graph(self, iri):
        exported = self.result("inspect", graph=iri)["document"]
        db = Store()
        db.load(input=json.dumps(exported), format=RdfFormat.JSON_LD)
        self.assertEqual(set(db.named_graphs()), {NamedNode(iri)})
        return db

    def ask(self, iri, pattern):
        return bool(
            self.graph(iri).query(f"ASK {{ GRAPH <{iri}> {{ {pattern} }} }}", prefixes=PREFIXES)
        )

    def upload(self, filename, raw):
        (self.base / filename).write_bytes(raw)
        return self.result("blob", file=str(self.base / filename))["ref"]

    def constant_component(self, name, value, *, properties="", version="1"):
        ref = self.upload("report.json", json.dumps(value).encode())
        return component(
            name,
            version=version,
            properties=properties,
            states=f"""
            :{name}-entry-{version} a n:Data ; n:source <urn:noema:blob:{ref}> ;
                n:mediaType "application/json" ; n:resultKey :Report ; n:next :end .
            :end a n:Final .
        """,
        )
