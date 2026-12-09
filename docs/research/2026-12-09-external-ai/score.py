"""Print deterministic offline scores. --time-repair additionally times in-memory edits."""
import argparse
import json
import re
from pathlib import Path
from time import perf_counter_ns

from rdflib import Graph, OWL, RDF, RDFS, SKOS, URIRef
from rdflib.namespace import PROV, DCTERMS

HERE = Path(__file__).resolve().parent
OBO = "http://purl.obolibrary.org/obo/"
CC = URIRef("https://creativecommons.org/licenses/by/4.0/")

def read(name):
    return json.loads((HERE / name).read_text())

def prf(expected, predicted):
    tp = len(expected & predicted)
    fp = len(predicted - expected)
    fn = len(expected - predicted)
    return {"tp": tp, "extra": fp, "missing": fn,
            "precision": tp / (tp + fp) if tp + fp else 0,
            "recall": tp / (tp + fn) if tp + fn else 0,
            "f1": 2*tp / (2*tp + fp + fn) if 2*tp + fp + fn else 0}

def triples(rows):
    def normalize(term):
        return re.sub(r"\s+", " ", term.strip().strip("'\x22`").replace("_", " ")).lower()
    return {tuple(map(normalize, row)) for row in rows
            if isinstance(row, list) and len(row) == 3 and all(isinstance(v, str) for v in row)}

def score_onto(arm):
    answers = read(f"outputs/{arm}.txt")
    reference = read("reference/ontourl.json")
    result = {}
    for task in ["U2", "L3", "L4", "L5"]:
        rows = [key for key in reference if key.startswith(task + "-")]
        counts = {"items": len(rows), "unknown": 0, "empty_array": 0, "exact": 0, "partial": 0}
        expected, predicted = set(), set()
        for key in rows:
            gold = reference[key]["reference"]
            value = answers.get(key)
            counts["unknown"] += value is None
            if task == "U2":
                counts["exact"] += value == gold
                continue
            counts["empty_array"] += value == []
            ref = triples(gold)
            pred = triples(value or [])
            counts["exact"] += pred == ref
            counts["partial"] += bool(ref & pred) and ref != pred
            # A triple appearing in two questions is counted twice by upstream micro F1.
            expected.update((key, t) for t in ref)
            predicted.update((key, t) for t in pred)
        if task == "U2":
            counts["accuracy"] = counts["exact"] / len(rows)
        else:
            counts.update(prf(expected, predicted))
        result[task] = counts
    return result

def nearest_bfo(edges, child):
    pending, visited, anchors = {child}, set(), set()
    while pending:
        node = pending.pop()
        if node in visited:
            continue
        visited.add(node)
        if node.startswith(OBO + "BFO_"):
            anchors.add(node)
        else:
            pending.update(p for c, p in edges if c == node)
    return anchors

def score_bfo(arm, time_repair):
    reference = read("reference/bfo.json")
    common = read("inputs/bfo.json")
    g = Graph()
    try:
        g.parse(HERE / f"outputs/{arm}.ttl", format="turtle")
    except Exception as exc:
        return {"rdf_parse": False, "error": str(exc)}
    known = {row["iri"]: label for label, row in reference.items()}
    subjects = set(g.subjects(RDF.type, OWL.Class))
    identities = dict(known)
    by_label = {}
    for s in subjects:
        labels = set(str(v) for v in g.objects(s, RDFS.label)) & reference.keys()
        if labels:
            label, = labels
            identities[str(s)] = label
            by_label.setdefault(label, set()).add(s)
    def identity(node):
        return identities.get(str(node), str(node))
    expected = {(label, known.get(p, p)) for label, row in reference.items() for p in row["parents"]}
    actual = {(identity(s), identity(o)) for s, o in g.subject_objects(RDFS.subClassOf)}
    covered, cited, originals, traced, reused, unplaced = set(), set(), set(), set(), set(), set()
    for row in common["terms"]:
        label = row["label"]
        for s in by_label.get(label, ()):
            covered.add(label)
            has_source = URIRef(row["source"]) in g.objects(s, PROV.wasDerivedFrom)
            defs = [str(v).removeprefix("Original: ") for predicate in
                    (SKOS.definition, URIRef(OBO + "IAO_0000115")) for v in g.objects(s, predicate)]
            has_definition = row["definition"] in defs
            if has_source: cited.add(label)
            if has_definition: originals.add(label)
            if has_source and has_definition: traced.add(label)
            iri = common["catalog"].get(label)
            if iri and (str(s) == iri or (s, OWL.equivalentClass, URIRef(iri)) in g
                        or (URIRef(iri), OWL.equivalentClass, s) in g):
                reused.add(label)
            if not list(g.objects(s, RDFS.subClassOf)): unplaced.add(label)
    extra = actual - expected
    missing = expected - actual
    repair = set(actual)
    tick = perf_counter_ns()
    for edge in extra:
        repair.remove(edge)
    for edge in missing:
        repair.add(edge)
    elapsed = perf_counter_ns() - tick
    assert repair == expected
    result = {"rdf_parse": True, "rows": len(reference), "covered": len(covered),
              "absent": sorted(reference.keys()-covered), "unplaced": sorted(unplaced),
              "parents": prf(expected, actual), "extra_parents": sorted(extra),
              "missing_parents": sorted(missing), "source_links": len(cited),
              "exact_definitions":len(originals), "traceable":len(traced), "reused":sorted(reused),
              "bfo_anchors_correct":sum(nearest_bfo(expected,c)==nearest_bfo(actual,c) for c in reference),
              "journal_article_parents":sorted(p for c,p in actual if c=="journal article"),
              "cc_by_4":any((s,p,CC) in g for s in g.subjects(RDF.type,OWL.Ontology)
                            for p in (DCTERMS.license,URIRef("http://purl.org/dc/elements/1.1/license"))),
              "edge_edits":len(extra)+len(missing)}
    if time_repair: result["apply_precomputed_edges_ns"] = elapsed
    return result

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--time-repair",action="store_true")
    args = ap.parse_args()
    scores = {a:score_onto(a) for a in ["ontourl-direct","ontourl-tool"]}
    scores.update({a:score_bfo(a,args.time_repair) for a in ["bfo-direct","bfo-method"]})
    print(json.dumps(scores,ensure_ascii=False,indent=2))
