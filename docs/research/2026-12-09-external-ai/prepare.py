"""Prepare materials from pinned upstream bytes. Python 3.12 + rdflib."""
import argparse
import ast
import csv
import hashlib
import json
import re
import subprocess
from pathlib import Path

from rdflib import Graph, Namespace, RDFS, URIRef

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ONTO = "571eb2c6770f339b7c4522f4c25e186ae9994abd"
METHOD = "d90c5900632510fb08ec7712d7e20832263451903d8bf39fa08a1e6ff0ca4b42"
IAO = "0f2155ff11a9ee31df406edf1bce9b0651c460b1a7dbcdfeb3a45f67db1d9207"
BASE = "https://example.org/draft"
CC = "https://creativecommons.org/licenses/by/4.0/"
OBO = Namespace("http://purl.obolibrary.org/obo/")

def digest(data):
    return hashlib.sha256(data).hexdigest()

def save(name, value):
    (HERE / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")

def ontology_rows(checkout):
    packets, keys, inventory = [], {}, []
    for split in ["1_2", "3_3", "3_4", "3_5"]:
        file, = (checkout / "benchmark").glob(split + "_*.csv")
        path = "benchmark/" + file.name
        raw = subprocess.check_output(["git", "-C", checkout, "show", ONTO + ":" + path])
        rows = [r for r in csv.DictReader(raw.decode("utf-8-sig").splitlines(keepends=True))
                if r["ontology"] == "Arts_Media_Entertainment/CIDOC_CRM"]
        rows.sort(key=lambda r: digest(("noema-20261209|" + r["identifier"]).encode()))
        inventory.append({"path":path, "sha256":digest(raw), "eligible":len(rows)})
        for n, row in enumerate(rows[:2], 1):
            qid = f"{row['task_id']}-{n}"
            packets.append({"id":qid, "question":row["question"], "options":row["options"]})
            ref = row["answer"] if split == "1_2" else [
                t["triple"] for t in json.loads(row["gold_triples"])]
            keys[qid] = {"identifier":row["identifier"], "source_file":row["source_file"],
                         "source_index":row["source_index"], "reference":ref}
    save("inputs/ontourl.json", packets)
    save("reference/ontourl.json", keys)
    save("receipts/csv.json", inventory)

def bfo_rows(source):
    assert digest(source.read_bytes()) == IAO
    graph = Graph().parse(source)
    ids = ["0000311","0000109","0000030","0000013","0000015",
           "0000310","0000088","0000027","0000100"]
    catalog_ids = ["0000311","0000310","0000027"]
    terms, keys, catalog = [], {}, {}
    for n, i in enumerate(ids, 1):
        iri = OBO["IAO_"+i]
        label = str(graph.value(iri,RDFS.label))
        row = f"urn:noema-study:source:{n:02d}"
        terms.append({"num":str(n), "label":label,
                      "definition":str(graph.value(iri,OBO.IAO_0000115)), "source":row})
        keys[label] = {"source":row, "iri":str(iri),
                       "parents":sorted(str(p) for p in graph.objects(iri,RDFS.subClassOf)
                                        if isinstance(p,URIRef))}
        if i in catalog_ids:
            catalog[label] = str(iri)
    save("inputs/bfo.json", {"terms":terms, "catalog":catalog, "license":CC})
    save("reference/bfo.json", keys)
    return terms

def method_text(source, terms):
    data = source.read_bytes()
    assert digest(data) == METHOD
    tree = ast.parse(data)
    # Extract only the upstream pure prompt function and its reference string.
    builder, = [n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="build_prompt"]
    bfo, = [n for n in ast.walk(tree) if isinstance(n,ast.Assign)
            and any(isinstance(t,ast.Name) and t.id=="BFO_TEXT" for t in n.targets)]
    builder.returns = None
    for arg in builder.args.args:
        arg.annotation = None
    ns = {"json":json, "BFO_TEXT":ast.literal_eval(bfo.value.func.value).strip()}
    exec(compile(ast.Module(body=[builder],type_ignores=[]),"<pinned build_prompt>","exec"), ns)
    meta = {"ontology_iri":BASE,"label":"document glossary","description":"Glossary draft",
            "title":"Document glossary","version":"1"}
    # Rows are already in the shared input. Avoid showing these twice in one arm.
    upstream = ns["build_prompt"](terms, meta)
    block = json.dumps(terms, ensure_ascii=False, indent=2)
    assert upstream.count(block) == 1
    return upstream.replace(block, "[Use the rows in the common input.]").replace(
        "https://creativecommons.org/publicdomain/zero/1.0/", CC)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("checkout",type=Path)
    ap.add_argument("method_file",type=Path)
    args=ap.parse_args()
    ontology_rows(args.checkout)
    terms=bfo_rows(ROOT / "src/kernal/datasets/ontology/iao.owl")
    (HERE/"inputs/bfo-method.txt").write_text(method_text(args.method_file,terms)+"\n")
