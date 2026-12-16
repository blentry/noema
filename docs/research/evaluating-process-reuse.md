# Evaluating Engineering Process Reuse

Noema's practical value depends on correct results, useful verification and reduced repeated work across related engineering tasks. Account for the effort spent defining and maintaining components alongside any reduction in later work. [Product scope](../architecture/README.md)

## Evidence from Engineering Tools

These published studies motivate evaluation questions. Their results apply to the tasks and methods the authors tested.

| Study or tool | Reported result or capability | Evaluation question |
| --- | --- | --- |
| GPUPhysBench | The 2026 preprint evaluated 50 GPU physics programming tasks. The top two model-agent combinations passed all 50 in one attempt. The fastest combination reached 90% of expert performance on 22% of the tasks. | Does a stored method avoid repeated implementation while preserving numerical correctness and the required performance? |
| EasyFoam | On 57 held-out OpenFOAM tasks, the paper reports 18 fully accepted cases before its skill update and 27 afterward. In the latter condition, 54 simulations completed. | Which checks separate process completion from an acceptable engineering result? |
| ModelCenter and EDEM | Their documentation describes simulation automation and connecting engineering applications. | What additional benefit comes from explicit contracts and evidence across the actual tools used by the engineer? |
| AiiDA and FMI | These projects document workflow provenance, checkpoints and exchange of simulation models. | Does the receiving process preserve model identity, source conditions and verification responsibilities? |

[GPUPhysBench paper](https://arxiv.org/abs/2609.35639) · [EasyFoam evaluation](https://arxiv.org/html/2611.14525v1#S4.T3) · [ModelCenter](https://www.ansys.com/products/connect/ansys-modelcenter) · [EDEM automation](https://blogs.sw.siemens.com/simcenter/automate-dem-simulation/) · [AiiDA](https://aiida.readthedocs.io/projects/aiida-core/en/stable/intro/index.html) · [FMI](https://fmi-standard.org/)

EasyFoam's extended benchmark also illustrates the difficulty of verification. The paper reports that 72 of 100 new tasks completed and six passed the full checks with its initial skill library. Its declared scope covers single-region simulations in OpenFOAM Foundation v13. Those results support examining both completion and acceptance. [Authors' paper](https://arxiv.org/abs/2611.14525) · [Published design](https://github.com/CAS-CLab/EasyFoam/blob/c29d11f99ed37235dead98fd25ac7e29cb2b5efe/README.md)

## What to Measure

| Measure | Record |
| --- | --- |
| Correctness | Independent checks against held-out cases, physical observations or justified reference calculations. |
| Serious errors | Incorrectly accepted claims, missing preconditions, source substitutions and lost uncertainty. |
| Repeated work | Reimplemented functions, resubmitted declarations, actual new calls and checked reuse events. |
| Time and resources | Wall and monotonic time, model usage, tool calls and human intervention. |
| Maintenance | Initial component authoring, reference preparation, contract revisions and future updates. |
| Transfer | What another process actually selected and used, including the new inputs and evidence. |

A shared quantity name or identical bytes do not establish a common source. Read the actual bindings and events when attributing reuse. A correct deliverable alone leaves the amount of work saved open.

## Compare Complete Tasks

Give the comparison groups the same models, source code, tools, documentation, time budget and held-out engineering task. Make the extra component facilities explicit. Fix scoring and stopping criteria before running, then independently evaluate the deliverables.

A useful sequence includes the first result, a changed criterion, changed inputs or implementation, a reopened session and a receiving project. Record each result and the complete task cost. Keep incomplete and failed attempts visible. Evaluate benefits against every declared comparison group using the same criteria.

For a one-off calculation, component authoring can add to the total effort. Related measurement, control or simulation tasks offer opportunities to reuse an established method. That opportunity needs evidence from actual subsequent work.

## Scientific Limits

A checker can share errors with the subject calculation. Reuse can carry those errors into later tasks. Independent references, counterexamples, uncertainty and applicability limits therefore remain part of the assessment.

A simulation component with a fixed model, explicit inputs and scoped checks can be selected in a larger process. The author declares its calls and bindings. The receiving run records whether its own claims are supported. Scientific credibility also depends on the context of use and the available physical evidence. [NASA modeling and simulation standard](https://standards.nasa.gov/standard/NASA/NASA-STD-7009) · [Evidence contract](../architecture/evidence-and-assessment.md)
