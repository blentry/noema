"""Serve a compact subject-indexed view of an actual Noema inspect response."""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
GRAPH = "urn:study:cidoc:7.1.3"
CIDOC = "http://www.cidoc-crm.org/cidoc-crm/"
RDFS = "http://www.w3.org/2000/01/rdf-schema#"
PREDICATES = ["label", "subClassOf", "domain", "range"]
SOURCE = "3f9c634092e34f65927ea73b6ac232cda724da927dd93ff9efb8624cfff562d2"

def call(action, payload):
    cfg = json.loads((BASE/"runtime.json").read_text())
    cmd = [cfg["python"], "-B", "-m", "kernal", "--workspace", str(BASE/"store"), action]
    start = time.monotonic()
    run = subprocess.run(cmd,input=json.dumps(payload),text=True,capture_output=True,
                         env={**os.environ,"PYTHONPATH":cfg["snapshot"]},check=True)
    response = json.loads(run.stdout)
    evidence = {"utc_end":datetime.now(timezone.utc).isoformat(),"action":action,
                "elapsed_s":time.monotonic()-start,
                "response_canonical_sha256":hashlib.sha256(
                    json.dumps(response,sort_keys=True).encode()).hexdigest()}
    return response["result"],evidence

def setup(source):
    from rdflib import Graph
    assert hashlib.sha256(source.read_bytes()).hexdigest() == SOURCE
    graph = Graph().parse(source,format="xml")
    # Whole schema projected independently of sample or reference answers.
    nodes = {}
    for subj,pred,obj in graph:
        name = str(pred).removeprefix(RDFS)
        if not str(subj).startswith(CIDOC) or name not in PREDICATES:
            continue
        if name == "label" and getattr(obj,"language",None) != "en":
            continue
        entry = nodes.setdefault(str(subj), {"@id":str(subj)})
        entry.setdefault(str(pred),[]).append({"@value":str(obj),"@language":"en"}
                                              if name=="label" else {"@id":str(obj)})
    nodes[GRAPH]={"@id":GRAPH,"@type":"http://www.w3.org/2002/07/owl#Ontology"}
    result, receipt = call("publish",{"kind":"ontology","document":{"@id":GRAPH,"@graph":list(nodes.values())}})
    print(json.dumps({**receipt,"response":result,"source_sha256":SOURCE,"nodes":len(nodes)}))

def inspect(selectors):
    if not selectors or any(not re.fullmatch(r"[EP]\d+i?",s) for s in selectors):
        raise ValueError("Supply CIDOC class or property codes, e.g. E5 P9 P9i")
    result, receipt = call("inspect",{"graph":GRAPH})
    documents = result["document"]
    nodes = [node for doc in documents for node in doc.get("@graph",[doc])]
    rows = {}
    for node in nodes:
        iri = node.get("@id","")
        if not iri.startswith(CIDOC): continue
        code = iri[len(CIDOC):].split("_",1)[0]
        if code not in selectors: continue
        rows[code] = {p:sorted(v.get("@id",v.get("@value","")).removeprefix(CIDOC)
                               for v in node[RDFS+p]) for p in PREDICATES if RDFS+p in node}
    view = {k:rows.get(k) for k in dict.fromkeys(selectors)}
    entry = {**receipt,"request":{"graph":GRAPH},"selectors":selectors,"readout":view}
    with (BASE/"calls.jsonl").open("a") as f: print(json.dumps(entry),file=f)
    print(json.dumps(view,ensure_ascii=False))

if __name__=="__main__":
    if sys.argv[1]=="--setup": setup(Path(sys.argv[2]))
    else: inspect(sys.argv[1:])
