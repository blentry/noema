# How Noema uses BFO in planning

Research note dated 2026-12-02.

A digital scale, a weighing, and the file containing the reading each have a distinct identity. The scale is a physical object. The weighing is a process that took place. The file carries information about that process. Noema uses BFO classes to describe objects, qualities, and processes, and IAO to describe information content. These distinctions inform the ontology checks that precede planning. They also let authors ask two separate questions. What does the file describe? Which activity produced it? [ISO 21838-2 electronic annex][iso] · [Official BFO definitions][bfo-text] · [IAO release][iao]

## Components, plans, and runs

| Item | Declaration in the core graph | Meaning for a weighing |
| --- | --- | --- |
| Components, claims, and ports | `Component`, `Claim`, and `Port` are IAO information content entities. | A specification for reading a weight is a reusable piece of knowledge. A claim states what needs support, and the ports describe the records the component receives or delivers. |
| Goals and plans | `Goal` is an IAO objective specification and `Plan` is a plan specification. | Both the objective of obtaining a reading and the steps for obtaining it can be written down before the experiment. |
| Workflow executions | `WorkflowRun` is both a BFO process and a PROV activity. | Executing the same plan twice produces two activities. Each records its actual inputs and artifacts. |
| Judgments | `Judgment` is both an IAO information content entity and a PROV entity. | “This check passed” is a conclusion that can cite evidence from the check. |

A domain author can assign separate IRIs to a particular scale, a particular acquisition, and a particular reading. IAO's *is about* relation identifies the object the reading describes. PROV usage and generation relations trace the reading to its source. A simulated reading also has a provenance chain, which leads back to a simulation run. [Noema core graph](../../src/noema/datasets/ontology/noema-core.ttl) · [Domain ontology extension example](../architecture/ontology-and-interoperability.md) · [PROV-O](https://www.w3.org/TR/2013/REC-prov-o-20130430/)

## Which ontologies enter planning?

The workspace installs and verifies BFO 2020, IAO `2022-11-07`, IOF Core `202603` and its annotation vocabulary, PROV-O, QUDT, UCUM, and Noema's ontology files. Only a subset of the installed files participates in a given check. The fixed base scope for classification consists of BFO, IAO, PROV-O, and Noema Core. IOF, Noema's engineering and verifier vocabularies, QUDT, and UCUM are optional domain graphs. They enter the scope through explicit selection in the call or through an OWL import from a selected graph. IOF Core has two OWL imports, one for BFO 2020 and one for the Annotation Vocabulary from the same IOF release. The loader checks SHA-256 digests, ontology and version IRIs, and import relationships against the lock file. [Local versions, graph names, and sources](../../src/noema/datasets/ontology/lock.json) · [BFO OWL axioms][bfo-owl] · [BFO RDF/XML file][bfo-rdf] · [IOF Core release notes][iof]

1. **Publication checks structure.** A new graph undergoes SHACL validation before it enters the workspace. For example, a node declared as a goal must specify at least one required output as an IRI. A graph that passes can still conflict with axioms in another ontology graph. [Local shapes](../../src/noema/datasets/ontology/shapes.ttl) · [Publication validation](../../src/noema/validation.py)
2. **Consistency checks precede planning.** `ontology.scope(dataset, graph_iris, extensions=())` starts with BFO, IAO, PROV-O, and Noema Core. It adds the explicitly supplied goal, knowledge, and model fact graphs and domain extensions, then follows `n:usesGraph`, `n:componentGraph`, and OWL imports to exact versions. The scope determines which installed modules enter classification. An import with no match or multiple matches is reported to the classifier and yields `unknown`. A logical contradiction yields `inconsistent` and stops route selection. With an `unknown` result, exploration can still use directly declared connections. The plan and final judgment retain the unverified semantic basis under `unverified`. [Scope construction](../../src/noema/ontology.py) · [Planning entry point](../../src/noema/api.py) · [Offline classification](../../src/noema/reasoning.py)
3. **Route selection uses inferred facts.** After a consistent classification, the planner can search for outputs using inferred subclass and equivalence relationships between named classes and the types of named individuals in scope, alongside the knowledge and model graphs. For example, if a selected extension declares *mass reference record* a subclass of *reference record*, a mass reference record becomes a candidate for a port requiring a reference record. The plan's `n:semanticBasis` points to the reasoning result for this check, which identifies the input graphs, digests, and evidence graph. [Plans and witnesses](../../src/noema/route.py) · [Result fields](../../src/noema/datasets/ontology/README.md)

## Which conclusions need further evidence?

**Disjointness requires specific premises.** Suppose an observation graph declares the same individual to be both a continuant and a process. HermiT reports an inconsistency when given that graph together with BFO. The contradiction follows from combining the class assertions in the observation graph with BFO's disjointness axioms. A class can also be defined in such a way that it can have no instances while the ontology as a whole remains consistent. Asserting that the class has an instance then introduces a contradiction. [BFO axioms][bfo-owl] · [Scope and disjointness tests](../../tests/semantics/test_reasoning.py)

**Missing information can be consistent with the axioms.** OWL uses open-world semantics. A reading without an acquisition date can be consistent with an ontology. If delivery requires a date, the author needs a shape that makes the field mandatory or a check in the workflow. To check whether observations conflict with BFO, pass both the observation graph and the relevant ontologies to `classify`. [W3C OWL 2 Primer][owl] · [SHACL Recommendation](https://www.w3.org/TR/shacl/)

**A type match still leaves engineering conditions to check.** For the same water sample, an initial temperature of 10 °C corresponds to 283.15 K, while a rise of 10 °C corresponds to a difference of 10 K. Connecting a value to an initial-temperature port requires checking its quantity kind, its role as a point value or a difference, its unit, and the identity of the object. Checking the value in a file can establish that the read operation returned the expected value. Assessing the accuracy of the scale also requires independent measurements, calibration, and error bounds. [Ports and routes](../architecture/planning-and-composition.md) · [Checks and physical evidence](../architecture/evidence-and-assessment.md)

[iso]: https://standards.iso.org/iso-iec/21838/-2/ed-1/en/
[bfo-text]: https://raw.githubusercontent.com/BFO-ontology/BFO-2020/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/BFO-2020-text.pdf
[bfo-owl]: https://github.com/BFO-ontology/BFO-2020/blob/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/owl/bfo-2020.ofn
[bfo-rdf]: https://github.com/BFO-ontology/BFO-2020/blob/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/owl/bfo-2020.owl
[iao]: https://github.com/information-artifact-ontology/IAO/blob/0269e68f3e685c512716439caeb2f3ccdf4646d9/iao.owl
[iof]: https://github.com/iofoundry/ontology/blob/Release_202603/core/README.md
[owl]: https://www.w3.org/TR/2012/REC-owl2-primer-20121211/
