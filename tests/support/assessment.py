"""Shared RDF fixtures for qualification and evidence tests."""

from hashlib import sha256

from pyoxigraph import Literal, NamedNode, Quad, RdfFormat, Store

from noema.assessment import assess
from noema.workflow import BLOB, n

def ex(name):
    return NamedNode("urn:test:assessment:" + name)


class CaseFixture:
    def setUp(self):
        self.db = Store()
        self.blobs = {}
        self.graph = ex("revision")
        self.input_ref = self.save(b"3")
        self.reference_ref = self.save(b'{"expected":6}')
        self.target_ref = self.save(b'def run(values, p):\n    return {"y": 2 * values["x"]}\n')
        claim_ref = self.save(b'def check(values, p):\n    return set(values) == {"y"}\n')
        checker_ref = self.save(
            b"def compare(values, p):\n"
            b'    return {"passed": values["y"] == p["reference"]["expected"]'
            b' and p["inputs"]["x"] == 3, "scope": p["scope"]}\n'
        )
        self.turtle(f"""
            :component a n:Component ; n:version "1" ; n:entry :target ;
                n:inputPort :in ; n:outputPort :out .
            :in n:portName "x" ; n:concept :number .
            :out n:portName "y" ; n:concept :number .
            :target a n:Bound ; n:source <{BLOB + self.target_ref}> ; n:function "run" ;
                n:realization "python" ; n:next :end .
            :end a n:Final .
            :case a n:QualificationCase ; n:component :component ; n:usesGraph :revision ;
                n:version "1" ; n:target "realization" ; n:realization "python" ;
                n:scope :scope ; n:goal :goal ; n:checker :checker ; n:oracle :reference ;
                n:axis "verification" ; n:expectedOutcome "pass" .
            :scope a n:FixedMaterialScope ; n:version "1" ; n:material :input .
            :input a n:Material ; n:port :offered ; n:source <{BLOB + self.input_ref}> ;
                n:mediaType "application/json" ; n:byteLength 1 .
            :offered n:portName "x" ; n:concept :number .
            :reference a n:Material ; n:source <{BLOB + self.reference_ref}> ;
                n:mediaType "application/json" .
            :goal n:scope :scope ; n:outputPort :out ; n:acceptance :claim .
            :claim n:statement "Double the input" ; n:verificationMethod "Compare with the independent reference" ; n:scope :scope ; n:checker :criterion ; n:minGrade 2 ; n:evidenceKind "test" .
            :criterion n:source <{BLOB + claim_ref}> ; n:function "check" .
            :checker n:source <{BLOB + checker_ref}> ; n:function "compare" .
        """)

    def turtle(self, triples):
        self.db.load(
            input=(
                "@prefix : <urn:test:assessment:> . "
                "@prefix d: <urn:test:assessment:domain/> . "
                "@prefix n: <https://w3id.org/noema/> . " + triples
            ),
            format=RdfFormat.TURTLE,
            to_graph=self.graph,
        )

    def save(self, raw):
        ref = "sha256:" + sha256(raw).hexdigest()
        self.blobs[ref] = raw
        return ref

    def replace(self, subject, prop, value):
        for q in list(self.db.quads_for_pattern(ex(subject), n(prop), None, self.graph)):
            self.db.remove(q)
        self.db.add(Quad(ex(subject), n(prop), value, self.graph))

    def source(self, subject, raw):
        ref = self.save(raw)
        self.replace(subject, "source", NamedNode(BLOB + ref))

    def select_verifier(self, name):
        from noema.verifiers import descriptor

        pin = descriptor("urn:noema:verifier:" + name)
        self.replace("case", "verifier", NamedNode(pin["verifier"]))
        self.replace("case", "verifierVersion", Literal(pin["version"]))
        self.replace("case", "verifierDigest", Literal(pin["digest"]))

    def result(self):
        return assess(
            self.db, ex("case"), [self.graph], load_blob=self.blobs.__getitem__, save_blob=self.save
        )
