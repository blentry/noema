# Ontologies and interoperability

A reference weight, a weighing, and a reading answer three different questions. You can place the weight on a scale. The weighing takes place at a particular time. You can write the reading to a file. Giving each a separate identifier lets you say which weighing a record describes. `MassReferenceRecord` is a class of records that a component can pass to other components.

## A laboratory extension

The complete `lab-ontology.jsonld` file appears below. The author chooses the graph name, the terms, and the basis for their definitions. A user publishes the file with `publish` and the kind `ontology`. The graph IRI identifies this revision in the workspace, the IRI of `owl:Ontology` identifies the domain ontology, and `owl:versionIRI` identifies its version. This ontology defines only domain terms, so it can be published before any weighing data exists.

```json
{
  "@context": {
    "lab":"urn:lab:", "obo":"http://purl.obolibrary.org/obo/",
    "owl":"http://www.w3.org/2002/07/owl#", "rdfs":"http://www.w3.org/2000/01/rdf-schema#"
  },
  "@id":"urn:lab:ontology-graph:v1",
  "@graph":[
    {"@id":"lab:ontology","@type":"owl:Ontology",
     "owl:versionIRI":{"@id":"urn:lab:ontology:1"},
     "owl:imports":[
       {"@id":"http://purl.obolibrary.org/obo/bfo/2020/bfo.owl"},
       {"@id":"http://purl.obolibrary.org/obo/iao/2022-11-07/iao.owl"}]},
    {"@id":"lab:ReferenceWeight","@type":"owl:Class",
     "rdfs:label":"Reference weight","rdfs:subClassOf":{"@id":"obo:BFO_0000040"}},
    {"@id":"lab:Weighing","@type":"owl:Class",
     "rdfs:label":"Weighing process","rdfs:subClassOf":{"@id":"obo:BFO_0000015"}},
    {"@id":"lab:MassReferenceRecord","@type":"owl:Class",
     "rdfs:label":"Mass reference record","rdfs:subClassOf":{"@id":"obo:IAO_0000030"}}
  ]
}
```

To record a physical experiment, create an instance for the particular weight and another for the weighing event. Use `obo:IAO_0000136` (is about) to link the weighing record to the object or event it describes. The record is an information artifact. The mass of the weight itself can be modeled as a BFO quality. Once you link the instrument, unit, raw file, acquisition identifier, and calibration evidence, the reading can inform a specific judgment. For objects mentioned in a simulation or a manual, preserve the source and the identity of the object as described there. [Core classes](../../src/noema/datasets/ontology/noema-core.ttl) · [Model import with a provenance report](../../src/noema/sysml.py)

Before choosing a relation, check what it implies about the entities involved. Declaring the class of weighing records to be a subclass of weighing processes would classify those files as processes. Use the "is about" relation for the subject a record describes. Use PROV generation or derivation relations to trace a record to the activity that produced it. When a component needs a more specific kind of file, a directed subclass relation from the supplied record class to the required record class can establish the match. The planner matches interfaces using type witnesses. Dedicated implementations or checks handle numeric conversions, clock alignment, and certificate validity periods separately. [Type witnesses in planning](planning-and-composition.md) · [Basis and limits of BFO classification](../research/2026-12-02-bfo-component-semantics.md)

## How the workspace processes an incoming graph

1. The publisher checks the graph identity, digest, component version, and required fields for the intended kind of publication. It then applies the declared shapes to their targets in the incoming graph. For example, the port shape requires exactly one concept and a nonempty name. SHACL runs on the incoming graph with ontology inference disabled. The publisher's structural checks cover the graph name, digest, and version identity. [Publisher](../../src/noema/graph_workspace.py) · [SHACL validator](../../src/noema/validation.py)
2. Proposal generation and plan checking use BFO, IAO, PROV-O, and Noema Core as shared axioms. They add the selected domain revisions, the closure of imports declared by the goal or components, and the knowledge and model facts needed for the judgment. Enable the IOF engineering alignment, QUDT, and UCUM through local imports or explicit selection in `ontology_graphs`. SHACL shapes check the structure of incoming graphs. Each OWL classification records the actual input graphs, their digests, and the provenance of its inferences. [Classifier](../../src/noema/reasoning.py)
3. The classifier resolves every import locally. If a graph is missing, an import cannot be resolved, or Java times out, the classifier records a retryable `unknown` result. A logical contradiction yields `inconsistent`. Both outcomes can be traced to the input graphs. The cache can reuse both consistent and inconsistent results. The result graph identifies the input digest, scope, and reasoner. The premise graphs retain the import declarations. A separate inference graph records the hierarchy of named classes, equivalent classes, and the types of named individuals. [Results and caching](../../src/noema/reasoning.py) · [Positive, negative, and timeout tests](../../tests/semantics/test_reasoning.py)

A counterexample can establish what an import covers. Assert that the same individual is both a reference weight and a weighing process. Classifying that observation graph together with the laboratory extension and its pinned dependencies should yield `inconsistent`. Classification depends on the definitions and axioms actually loaded. A missing acquisition date is usually logically consistent. To require a date, define a shape that covers the record or add an explicit check.

An ontology's logical IRI, version IRI, and published graph IRI in the workspace can differ. Reasoning and withdrawal impact analysis use the same local resolution. If an import IRI matches several published revisions, classification returns `unknown`. Change the import to a unique `versionIRI` and publish the corresponding revision of the source graph, then classify again. To check a specific scope and its local dependencies separately, pass `graphs` to `classify`.

## How the goal determines the scope

`propose` searches backward for providers from the required deliverables, activities, and adopted decision methods. Each method's `premises` can introduce further methods and required inputs. The planner looks for separate implementations of components and follows the required inputs upstream. Pinned references such as `n:usesGraph`, `n:componentGraph`, and `n:implementationGraph`, along with `owl:imports`, bring in entire source graphs. Referencing a material from another component does not automatically require solving the separate problem that component can solve. `knowledge_graphs` limits the candidate knowledge searched. Explicitly listed model facts contribute to the current judgment. An ordinary query does not also adopt library models that describe other contexts.

Suppose an instrument delivers a `lab:Measurement` and the goal requires a `lab:Report`. A separate revision states `lab:Measurement rdfs:subClassOf lab:Report`. The search can report the direction of this edge and its graph name in `mapping_opportunities`. A user can `adopt` that revision in the goal or pin it with `n:usesGraph`. If the edge belongs to a domain ontology, include it through `ontology_graphs`. Definitions already pinned by a provider enter the corresponding dependency closure. Exact unit conversion checks direction, quantity kind, and role together. A separate conversion rule must likewise be included in the basis for the connection. Neither similar terminology nor a suggested mapping authorizes a connection.

The index locates named classes, equivalences, and instance types. Intersections, unions, enumerations, and property domains provide further search clues. OWL classification over the full scope and the port checks determine whether complex expressions are satisfied. If the search cannot fully expand a restriction or resolve a semantic disagreement, it can describe the issue in `unresolved` and set `incomplete`. In that case, a failed search cannot establish that no route exists or justify automatic selection of an optimal route.

`check-plan` reconstructs the basis for its checks from the ordered calls submitted, the goal, the adopted graphs, and the sources of inherited ports. It also checks an empty call sequence. It expands the set of candidates for comparison only when asked to assess optimality. If classifying the combined candidates yields a contradiction or an unknown result, the planner checks the required graphs and each candidate's full dependencies separately. It excludes candidates that fail in isolation. If a conflict arises only in combination, the planner preserves the disagreement without arbitrarily choosing a side. A contradiction within the goal itself or an explicitly adopted model blocks the question.

In `semantic_check`, `selected_graphs` and `pins` together make up the `source_graphs` actually classified. `bridges` lists the grounds for connections included in the scope. `conflicts` and `unresolved` retain references to the corresponding results. Only connections a candidate actually uses have port witnesses for this question.

## Classification cache

The original named graphs and their names jointly determine `input_digest`, the result for this question, and the identity of the evidence for its premises. The classification cache has a separate key based on normalized logical inputs, pinned module digests, the reasoner version, and the version of the transformation rules. The classifier resolves and checks imports before consulting the cache. An unknown result does not count as a successful cache entry. `semantic_check.cache` reports the `key` and whether this lookup was a `hit`. The classifier rebinds inferences to the current goal. Premises and inference records for the earlier question keep their original identifiers.

For example, when only the available working hours change on a factory order, the annotation value of `n:inputValues` stays with each question. Questions with the same logical structure can reuse a classification. The first revision of the original question adds `n:revises` and `n:inherit`, which requires reclassification. IRIs used solely to identify the current goal and its immediate predecessor can be renamed consistently. If an identifier also denotes another entity or participates in additional references, it keeps its original name. Changes to units, objects, port constraints, property assertions, anonymous restrictions, and RDF lists still contribute to the classification digest. After reusing a classification, the planner still checks the current question's connections, materials, and evidence.

[Search and mappings](../../src/noema/semantic_index.py) · [Scope and conflicts](../../src/noema/planning_scope.py) · [Planning counterexamples](../../tests/planning/test_planning_scope.py)

## Pinned sources

| Source | What the workspace uses |
| --- | --- |
| BFO 2020 | Upper-level categories and axioms from the pinned official BFO OWL file. The disjointness of processes and continuants can expose the modeling error of placing the same individual in both classes. |
| IAO | The file declares version `2022-11-07`. It defines the concept of an information content entity, the "is about" relation, and other terms. |
| IOF Core | Release `202603`, enabled by import or explicit selection. Core imports BFO 2020 and the Annotation Vocabulary from the same IOF release. The package includes both files. |
| PROV-O | The 2013-04-30 Recommendation. Execution events can use it to record the artifacts they used and generated. |
| QUDT and UCUM | QUDT 3.5.4 terms selected as needed and offline UCUM 2.2 data on units and prefixes. Quantity kinds, units, readings, and the objects they refer to are represented separately. |
| Noema | The core graph declares components, goals, plans, executions, judgments, and related concepts. A separate shapes graph supports publication checks. |

The package lets you verify the source, actual identifiers, graph name, file, and SHA-256 digest of each pinned module. The loader checks the files and the graphs installed in the workspace. Save the planner's `semantic_check.source_graphs` alongside `input_digest` to record the graphs actually selected. [Offline lock file](../../src/noema/datasets/ontology/lock.json) · [Sources and licenses](../../src/noema/datasets/ontology/README.md) · [Loader](../../src/noema/ontology.py)

Domain authors can publish SHACL shapes as versioned ontology graphs. For example, a shape for temperature records can require a unit for every reading. In the named graph to be published, use the graph's own IRI as the subject and point `n:shapesGraph` to the shapes graph. Both publication and preview run the shape and report the specific path of any violation. The publication IRI and content digest of the shapes graph identify the rules applied.
