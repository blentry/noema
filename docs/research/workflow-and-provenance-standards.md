# Workflow and Provenance Standards

This comparison uses versions reviewed on December 10, 2026. **CWL 1.2.1** describes executable workflows, **W3C PROV-O** represents activities and provenance relationships, and **Workflow Run RO-Crate 0.6.0** packages workflow definitions, run records and artifacts. **CWLProv 0.6.0** illustrates a provenance profile for CWL runs.

The specifications provide sources for describing steps, recording activities and packaging results. A Noema component declares its process and claims in JSON. Its Program and ledger retain explicit calls, artifacts, checkpoints and judgments. The sections below distinguish those current contracts from the external standards being compared.

## Versions and standards status

| Standard | Version at the time of review | Scope | Primary sources |
| --- | --- | --- | --- |
| W3C PROV-O | W3C Recommendation, 2013-04-30 | Represents provenance through Entity, Activity, Agent, and their relationships. Supports extensions with domain terms. | [PROV-O specification and status](https://www.w3.org/TR/2013/REC-prov-o-20130430/) |
| CWL | 1.2.1, with `cwlVersion: v1.2` still used in documents | Workflow and tool definitions, parameter types, dependency graphs, and execution requirements. | [CWL 1.2.1 Workflow specification](https://www.commonwl.org/v1.2/Workflow.html) · [1.2.1 release history](https://github.com/common-workflow-language/cwl-v1.2/releases) |
| SysML | OMG formal specification 2.0, with 2.1 Beta 2 in the RTF process | Model semantics for systems, parts, behaviors, and relationships. | [SysML 2.0 specification page](https://www.omg.org/spec/SysML/About-SysML/) · [2.1 Beta 2 release notes](https://github.com/Systems-Modeling/SysML-v2-Release/releases) |
| RO-Crate | 1.3, released 2026-06-22 as a community Recommendation | Uses `ro-crate-metadata.json` to describe a package of files, contextual entities, and their relationships. | [RO-Crate 1.3 specification](https://www.researchobject.org/ro-crate/specification/1.3/index.html) |
| Workflow Run RO-Crate | 0.6 (release 0.6.0, 2026-09-07) | The Process Run, Workflow Run, and Provenance Run profiles describe tool runs, workflow runs, and step-level details, respectively. | [Workflow Run 0.6](https://w3id.org/ro/wfrun/workflow/0.6) · [Provenance Run 0.6](https://w3id.org/ro/wfrun/provenance/0.6) · [Release history](https://github.com/ResearchObject/workflow-run-crate/releases) |
| CWLProv | Latest published release at review time, 0.6.0 | Conventions for encoding evidence from CWL executions with BagIt, Research Object, and PROV. | [CWLProv 0.6.0 release notes](https://github.com/common-workflow-language/cwlprov/releases/tag/0.6.0) · [Persistent identifier for 0.6.0](https://w3id.org/cwl/prov/0.6.0) |

The [CWL 1.3.0-dev1 draft](https://www.commonwl.org/v1.3/Workflow.html) introduced Loop and looping subworkflow constructs. It was still under development at the time of review. This study uses the stable 1.2.1 specification to describe the interoperable CWL features available at the time. [Original version identifier](https://w3id.org/cwl/v1.3.0-dev1)

The CWLProv repository describes the project as an informal profile. The latest release notes at the time identified version 0.6.0 and described changes to the log directory and the policy for taking snapshots of input files. [CWLProv 0.6.0 release notes](https://github.com/common-workflow-language/cwlprov/releases/tag/0.6.0)

## What the standards model

### CWL describes an executable graph of processes

A CWL Workflow is a process with input parameters, output parameters, and steps. A step's `run` field points to a `CommandLineTool`, another `Workflow`, or another process definition. Step parameters connect upstream values to downstream ports. These data connections determine execution dependencies. Independent steps can run concurrently. `SubworkflowFeatureRequirement` explicitly requires the execution platform to support nested workflows. Scatter can split array inputs into independent jobs for a step. [CWL 1.2.1 §§3.1, 4, 4.3, 4.3.14](https://www.commonwl.org/v1.2/Workflow.html#Workflow)

CWL also defines types and data structures for inputs and outputs at the workflow, step, and tool levels. File ports can specify formats, and compound records can have fields. These types primarily govern data transfer and validation at runtime. A type alone does not establish domain meaning, units, or the conditions under which a scientific method applies. [CWL 1.2.1 §§4.1, 4.2, 4.3](https://www.commonwl.org/v1.2/Workflow.html#WorkflowInputParameter)

The CWL execution model defines a process as a unit that receives inputs, performs a computation, and produces outputs. It distinguishes the execution platform from the actual hardware and software environment. A platform may implement just the command-line tool description portion of the standard. A valid CWL workflow can therefore require features that some platforms lack. [CWL 1.2.1 §§2.1, 3.1, 3.3](https://www.commonwl.org/v1.2/Workflow.html#Execution_model)

CWL specifies how steps connect and run. It leaves open how to fuse the source code of several implementations, optimize a mechanical system as a whole across component boundaries, or prove that fusion preserves behavior. If implementation fusion means reducing calls across boundaries or combining operators, that optimization belongs to the tool, engine, or specific implementation. Noema's architecture documentation likewise assigns code fusion and whole-system mechanical optimization to the relevant implementations and tools. [CWL 1.2.1 execution model](https://www.commonwl.org/v1.2/Workflow.html#Execution_model) · [Noema process definitions](../architecture/processes.md)

### PROV records execution provenance

PROV-O uses `prov:Activity` for an activity that uses or generates entities over a period of time, `prov:Entity` for data or other things, and `prov:Agent` for a party responsible for an activity or entity. The relations `prov:used`, `prov:wasGeneratedBy`, `prov:wasAssociatedWith`, `prov:wasInformedBy`, and `prov:wasDerivedFrom` can trace provenance across workflow runs, inputs, steps, and outputs. A `prov:Plan` can represent the plan an activity followed. [PROV-O §§3.1–3.3 and term index](https://www.w3.org/TR/2013/REC-prov-o-20130430/#description-starting-point-terms)

A PROV Plan is a general type of entity. The specification leaves the plan's structure, steps, and execution procedure open. PROV supplies a general provenance layer. A specialized format such as CWL can supply the execution semantics of the workflow graph. [PROV-O `prov:Plan`](https://www.w3.org/TR/2013/REC-prov-o-20130430/#Plan)

### RO-Crate packages plans, runs, and files

Workflow Run Crate 0.6 describes the main workflow as a `ComputationalWorkflow` and an actual run as a `CreateAction`. A `FormalParameter` can represent an input or output slot of the workflow. The objects and results of a particular run link to those slots. Provenance Run Crate 0.6 can also represent step definitions, step executions, tool executions, and intermediate artifacts, and can describe subworkflows recursively. The specifications explicitly distinguish a workflow defined before execution from the record of what actually ran. [Workflow Run Crate 0.6 overview](https://www.researchobject.org/workflow-run-crate/profiles/0.6/workflow_run_crate/) · [Provenance Run Crate 0.6 overview](https://www.researchobject.org/workflow-run-crate/profiles/0.6/provenance_run_crate/)

RO-Crate packages files and metadata for delivery. Execution is outside its remit. The Workflow Run profile records the workflow engine as context for the run, and the Provenance Run profile can supply step-level detail. Including parameters, inputs, and outputs helps reconstruct the context. The profile alone cannot guarantee deterministic behavior, a fully pinned environment, or correct results. [RO-Crate 1.3 structure, data entities, and provenance](https://www.researchobject.org/ro-crate/specification/1.3/index.html) · [Workflow Run Crate 0.6 overview](https://www.researchobject.org/workflow-run-crate/profiles/0.6/workflow_run_crate/)

### CWLProv maps CWL steps to provenance records

The CWLProv PROV profile uses `wfprov:WorkflowRun` for the top-level workflow execution and `wfprov:ProcessRun` for step executions. It links definitions, tools, inputs, and outputs through `prov:Plan`, `prov:used`, `prov:wasGeneratedBy`, and association relations. A run package can include CWL sources, the main job's inputs, file data, checksums, run logs, and PROV representations. The conventions allow a nested workflow to have its own provenance file linked from the parent step record. [CWLProv PROV profile](https://github.com/common-workflow-language/cwlprov/blob/main/prov.md) · [CWLProv BagIt profile](https://github.com/common-workflow-language/cwlprov/blob/main/bagit.md)

CWLProv is an implementation example of how to connect CWL and PROV. It has no W3C Recommendation status. At the time of review, examples in the repository's profile still used the persistent identifier for 0.4.0 even though the release page marked 0.6.0 as the latest version. Implementations should pin the profile version and specific serialization conventions they actually use. CWLProv files make a run easier to verify. A higher-level execution model still has to define recovery, plan acceptance status, and the conclusions drawn from checks. [CWLProv 0.6.0 release](https://github.com/common-workflow-language/cwlprov/releases/tag/0.6.0) · [Repository PROV profile](https://github.com/common-workflow-language/cwlprov/blob/main/prov.md)

### SysML v2 models composition separately from execution records

The interpretation of part relations in an ontology depends on the category of entity. BFO 2020 models continuant parts separately from occurrent parts. For example, `has continuant part` describes a structural relation between continuants, and `has occurrent part` describes composition among occurrents. These relations identify the parts of an entity. They establish neither an executable sequence of steps nor a record of a particular run. [BFO 2020 OWL 2 core ontology, `has continuant part` and `has occurrent part`](https://github.com/BFO-ontology/BFO-2020/blob/master/21838-2/owl/bfo-core.ttl)

In SysML v2, a definition classifies instances and a usage places a definition in context. A Part Definition describes a kind of system or component. Part Usages can nest to form a tree of system parts. A composite usage specifies that a part belongs to the structure of a containing instance, with implications for both structure and lifecycle. A part can represent different levels of abstraction, from a logical design to a concrete implementation. [SysML 2.0 §§7.6.1, 7.6.3, 7.11.1](https://www.omg.org/spec/SysML/2.0/Language/PDF)

Action Definition and Action Usage describe behavior over time. Parameters can represent inputs and outputs, and nested action usages can form a tree of subactions. A Perform Action Usage can specify that a part performs an action during its lifetime or that one action invokes another. [SysML 2.0 §7.17.1](https://www.omg.org/spec/SysML/2.0/Language/PDF)

These system and behavior models have formal semantics. A Part Usage tree and its action definitions describe the model. Establishing that a particular execution took place also requires linking the model or implementation revision to an actual run record and its inputs and outputs. The SysML 2.0 language specification leaves open how to generate that record or map it to a provenance format. This interpretation follows from comparing the SysML model element definitions with PROV's model of run records. [SysML 2.0 §§7.6, 7.11, 7.17](https://www.omg.org/spec/SysML/2.0/Language/PDF) · [PROV-O Activity, Plan, and hadPlan](https://www.w3.org/TR/2013/REC-prov-o-20130430/#Plan)

## How the standards fit Noema

| Noema concern | What the standards provide | What Noema still defines |
| --- | --- | --- |
| Combining several tools into one implementation | CWL's directed dependency graph, step inputs and outputs, subworkflows, and scatter can form the internal execution graph of a pinned implementation. | Explicit call bindings, checks on component revisions and ports, and witnesses for domain type matches. |
| Embedding an implementation in a larger process | A `run` step can execute a local CWL workflow. A composite Noema component can also declare its own outer steps and invoke subcomponents. | The sequence of calls across components, conditional branches, acceptance status, and handoffs across stages. |
| Identifying a particular execution | PROV's Activity and Entity relations and RO-Crate's CreateAction can represent an execution and its inputs and outputs. | The run ID, Program fingerprint, dependency digests, recovery checkpoints, request keys and recovery policy. |
| Submitting execution evidence | CWLProv or RO-Crate can package workflow sources, run context, files, checksums, and step provenance. | How to evaluate result checks, the scope of the evidence, and the decision to accept or reject. |
| Reproducing a computation | CWL's typed parameters and runtime requirements, RO-Crate's packaged inputs and outputs, and PROV's provenance relations help reconstruct the run context. | Pinned engine and implementation versions, environment and dependency digests, scientific justification, repeatability tests, and recovery behavior. |

A Noema `run` step selects the CWL driver. The surrounding process declares bindings, checks and questions. The ledger records the Program fingerprint, run ID, checkpoints and judgments. [Execution and recovery](../architecture/execution-and-recovery.md) · [Process definitions](../architecture/processes.md)

For a joint implementation, record the selected component revision, the member mappings and the actual invocation. In a PROV representation, the component definition can serve as a `Plan`, linked to the activity through `hadPlan`. Identify the implementation bytes, actual inputs and outputs as well.

Record one observed invocation when the implementation supplies only one execution trace. Record internal subactivities when they were actually observed. This follows the distinction between a declared process and the activities recorded during execution. [PROV-O §3.1, `prov:hadPlan`](https://www.w3.org/TR/2013/REC-prov-o-20130430/#hadPlan) · [CWLProv workflow and step run records](https://github.com/common-workflow-language/cwlprov/blob/main/prov.md) · [Noema process definitions](../architecture/processes.md)

A joint implementation needs explicit mappings to the inputs, outputs and checks of the components it covers. Keep its actual invocation distinct from the member obligations. A [component bundle](../architecture/file-library.md) includes pinned component definitions, assets and selected run records.

## What the evidence establishes about reproducibility

CWL can pin tool definitions, parameter structures, and runtime requirements. The specification recognizes that the execution environment also includes hardware, the operating system, software libraries, packages, and data. The execution platform still schedules the work and sets up the environment. Alongside the CWL document, record the specific engine version, immutable software and container identifiers, input content digests, and run parameters. CWL's `WorkReuse` explicitly assumes that the same code and inputs produce the same results. It allows reuse to be disabled for tools that violate that assumption. [CWL 1.2.1 §§3.1, 4.3.10–4.3.11](https://www.commonwl.org/v1.2/Workflow.html#WorkReuse)

RO-Crate and CWLProv provide portable provenance records and file packages. They can identify the recorded run and inputs that produced an output. A provenance graph alone cannot establish that a scientific result is correct or that an external side effect succeeded. Those conclusions require independent check evidence and action receipts. [CWLProv PROV profile](https://github.com/common-workflow-language/cwlprov/blob/main/prov.md) · [Noema evidence and assessment](../architecture/evidence-and-assessment.md)

## Conclusion

CWL can implement a declared `run` step. Noema compiles the enclosing process, records checkpoints and judges its claims. PROV, CWLProv and Workflow Run RO-Crate provide reference models for representing or exchanging provenance. The current Noema delivery and bundle formats are described in the [library guide](../architecture/file-library.md). A standard's ability to describe evidence does not establish that a particular result satisfies its scientific claims.
