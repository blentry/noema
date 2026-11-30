# Semantic vocabularies and typed interfaces

Ports refer to concepts by stable absolute IRI. Their authoring vocabulary is pinned by the Component or Goal. A vocabulary package contains term definitions, language-tagged labels, selected external identifiers, and scoped mappings. A library Snapshot fixes the available published vocabulary packages. Project vocabulary packages can be supplied for one planning request.

Every term has a kind such as artifact type, quantity kind, property, subject type, frame, protocol, environment, geometry, tolerance, or resource. UCUM unit symbols are parsed through the pinned unit vocabulary with case preserved. Vocabulary packages are independently versioned. Component interfaces pin the vocabulary package digests needed to interpret their terms.

## Discovery and connection

Term discovery uses stable identifiers, labels, definitions, language, kind, package scope, and use locations. Label and broader/narrower matches can find candidates. They do not make a port assignable. Equal labels in different authoring namespaces remain distinct until a mapping establishes their relation.

The planner checks typed connections in one semantic scope. It distinguishes:

- artifact representation and encoding;
- quantity kind, UCUM unit, and point/difference role;
- property and the concrete object measured;
- coordinate frame and direction;
- protocol, geometry, environment, resource, and declared ranges;
- named fields within structured JSON artifacts.

Producer output ranges must be contained in consumer input ranges. A subject type does not identify a project instance. Instance bindings are local to one invocation and are unified only where the selected call explicitly requires the same object. Two different water tanks remain different subjects even when their measurements share units and quantity kinds.

Unit conversion is a directional operation. A point of 10 °C converts to 283.15 K, while a temperature difference of 10 °C converts to 10 K. A difference alone cannot supply an initial temperature. Quantity kinds with the same dimension vector, such as energy and torque, remain distinct.

## Representation and adapters

Each artifact type defines either JSON or opaque-byte encoding. The runtime follows that declaration instead of guessing from file contents or media labels. Structured JSON ports can declare semantic facets at the JSON Pointers actually consumed by a Component. For example, a beam record can contain length in mm, elastic modulus in MPa, and a dimensionless Poisson ratio without assigning one unit to the entire document.

When a direct connection fails, bounded planning may insert one or more published conversion Components. Every adapter has typed inputs, outputs, assumptions, effects, and checks, and its invocation appears in the frozen call graph. A relation that changes values, coordinates, calibration, or data representation must use an executable Component. Conditional mappings remain obligations until the current Goal, material, or checker establishes their prerequisites.

## External vocabularies

The standard vocabulary package pins a selected QUDT release for quantity kinds and quantity/unit metadata, together with UCUM 2.2 unit codes. External Turtle sources are imported from local submitted bytes and projected into versioned vocabulary packages. Import records retain the source digest, revision, selected identifiers, and original predicates. SKOS labels and mappings help navigation but do not authorize execution.

SysML v2/KerML model import is a separate extension. A conforming model exchange archive may provide source definitions and ports, but any projection must report unresolved model constructs. A binding or bidirectional interface does not by itself specify a directed artifact-producing call.

The implementation uses the same fixed semantic context for discovery, goal and Method matching, Component publication, planning, material validation, execution, handoff, and recovery. Reports and frozen plans retain vocabulary package references and the registry Snapshot. Supplementary materials are checked against their own declaring vocabulary inside that fixed plan context.

See the [semantic management design](../research/2026-11-26-semantic-management.md) for the standards comparison, relationship rules, author workflow, and theoretical limits.
