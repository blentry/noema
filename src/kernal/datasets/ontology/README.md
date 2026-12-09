# Offline ontology modules

Each module has a local file, a SHA-256 digest and a workspace graph IRI in
`lock.json`. `ontology.load(dataset)` checks the bytes before installing the
graphs. For the external OWL documents it also checks the ontology IRI, version
IRI and import declarations. Opening a workspace with an altered pinned graph
raises an error naming the graph. Repeated loads compare RDF content across
blank-node renamings.

| Module | Pinned source | Local representation |
| --- | --- | --- |
| BFO | BFO 2020, ISO 21838-2 OWL artifact, commit `9029787b` | Upstream RDF/XML. CC BY 4.0 in `BFO-LICENSE`. |
| IAO | Version IRI and version info both identify `2022-11-07`, upstream commit `0269e68f` | Merged RDF/XML with its own BFO/RO material and zero OWL imports. CC BY 4.0 in `IAO-LICENSE`. |
| IOF Core | Release `202603`, published September 3, 2026, commit `0c5af080` | Upstream `core/Core.rdf`. MIT in `IOF-LICENSE`. |
| IOF Annotation Vocabulary | Same release and commit | Upstream `core/meta/AnnotationVocabulary.rdf`. Its version IRI contains `202603` and its version-info literal says `202502`. MIT in `IOF-LICENSE`. |
| PROV-O | W3C Recommendation of April 30, 2013 | W3C vocabulary RDF/XML, including its version IRI. W3C license and attribution in the upstream recommendation. |
| QUDT | 3.5.4 | Curated quantity kinds and units. Source file hashes and selected terms are in `../semantic/sources.json`, license in `../semantic/LICENSE`. |
| UCUM | 2.2, XML revision date June 17, 2024 | Derived RDF for offline lookup. Units retain their case-sensitive codes. Alternate case-insensitive codes use a separate property. Prefix identifiers are separate from units such as meter. License in `ucum-2.2-LICENSE.md`. |
| Noema engineering vocabulary | Local release `1.0.0` | Domain vocabulary importing IOF Core. It defines `ResearchMethod` and IOF alignments. |
| Noema verifier vocabulary | Local release `1.0.0` | Domain vocabulary for verifier, measurement and certificate terms. |
| Noema core and SHACL | Local releases listed in `noema_modules` | Core is part of the base reasoning scope. SHACL shapes are structural validation input only. |

`ontology.load(dataset)` installs and verifies every packaged source graph. This
does not mean every installed graph is used in every logical check. The default
application scope built by `ontology.scope` contains BFO, IAO, PROV-O and Noema
core. IOF Core, its annotation vocabulary, Noema engineering and verifier
vocabularies, QUDT and UCUM are domain modules. Add a domain graph explicitly
or reach it through an OWL import from a selected graph. SHACL is never added to
the OWL reasoning scope.

IOF Core imports exactly two version IRIs. The first ends in
`/obo/bfo/2020/bfo.owl` and resolves to the BFO project's pinned
`21838-2/owl/bfo-2020.owl`. The second ends in
`/202603/core/meta/AnnotationVocabulary/` and resolves to the IOF file from the
same release as Core. Both imported files have zero further OWL imports. The
complete source URLs and file hashes are in the lock. SysML and KerML versions
under `adapter_standards` identify adapter targets.

## Classification

```python
from pyoxigraph import Store
from kernal import ontology
from kernal.reasoning import classify

dataset = Store()
ontology.load(dataset)
graphs = ontology.scope(
    dataset,
    ["urn:lab:goal:calibration", "urn:lab:knowledge:components"],
    extensions=["urn:noema:ontology:iof-core:202603"],
)
result = classify(dataset, graphs, timeout_seconds=90)
```

`ontology.scope` always includes the four base graphs, then keeps the requested
goal, knowledge and model fact graphs. It follows exact `n:usesGraph` and
`n:componentGraph` pins and resolves OWL imports against packaged and published
source graphs. `extensions` is for explicitly selected domain vocabularies.
IOF Core brings its pinned BFO and annotation imports into the selected scope.
An unrelated installed vocabulary stays out. Missing imports remain unresolved,
and imports with multiple source owners remain ambiguous, so `classify` returns
`unknown` with the offending IRI. Derived premise, inference and evidence graphs
are not import documents. Calling `classify` directly with an empty graph list
checks an empty ontology. The `ontology.scope` helper is the application entry
point that adds the base semantics.

The installed Owlready2 distribution supplies the HermiT JAR and patched CLI
classes. The executable is `java` on PATH. The JVM receives a local N-Triples
union after all imports have been checked. The source graphs and evidence retain
the import declarations. The timeout bounds the JVM process, including its OWL
parser, consistency check, class hierarchy and realization of named individuals.
RDF loading, canonicalization, evidence storage and cache lookup take additional
time. The JVM uses a maximum Java heap of 1 GiB.

The result includes `status`, `source_graphs`, `input_digest`, `cache_key`,
`reasoner`, `result_ref`, `evidence_graph` and `inferred_count`. The result IRI
names its metadata graph. The evidence graph holds the union of asserted triples.
For definitive results, `reasoning_graph` names the additional direct types,
named subclass relations and class equivalences reported by HermiT. The
inconsistent case has zero inferred triples. A consistent ontology may contain
unsatisfiable classes. SHACL checks run separately.

The cache key covers the selected graph IRIs, canonical RDF including blank
nodes and import statements, selected module hashes, classifier settings,
PyOxigraph version and HermiT implementation bytes. Both definitive outcomes
are reusable across workspace reopen. Timeouts, unavailable Java and unsupported
logical datatypes produce inspectable, retryable `unknown` attempts. Keep a
result's source graphs at their published revisions to trace individual facts
in its evidence back to their named graphs.

[IOF release](https://github.com/iofoundry/ontology/releases/tag/Release_202603)
· [IAO source](https://github.com/information-artifact-ontology/IAO/blob/0269e68f3e685c512716439caeb2f3ccdf4646d9/iao.owl)
· [BFO source](https://github.com/BFO-ontology/BFO-2020/blob/9029787b007ac8ac4afa735134db4b9574eda746/21838-2/owl/bfo-2020.owl)
· [PROV-O recommendation](https://www.w3.org/TR/2013/REC-prov-o-20130430/)
