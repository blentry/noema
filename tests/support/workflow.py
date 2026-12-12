"""Shared workflow graph builders and RDF constants."""

from hashlib import sha256

from pyoxigraph import NamedNode, RdfFormat, Store
N = "https://w3id.org/noema/"

PROV = "http://www.w3.org/ns/prov#"

PLAN = "urn:test:plan"

EXEC = "urn:test:execution"

KNOWLEDGE = "urn:test:knowledge:revision:1"

PREFIX = f"@prefix n: <{N}> . @prefix : <urn:test:> . "

BLOB = "urn:noema:blob:"

def chart(states, *, start="start", header="", db=None):
    if db is None:
        db = Store()
    document = f"""<{PLAN}> {{
        <{PLAN}> n:entry :{start} ; n:usesGraph <{KNOWLEDGE}> . {header}
    }} <{KNOWLEDGE}> {{ {states} }}"""
    db.load(input=PREFIX + document, format=RdfFormat.TRIG)
    return db

def digest(raw):
    return "sha256:" + sha256(raw).hexdigest()

def objects(db, subject, prop, graph=EXEC):
    return {
        q.object
        for q in db.quads_for_pattern(NamedNode(subject), NamedNode(prop), None, NamedNode(graph))
    }
