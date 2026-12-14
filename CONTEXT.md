# Noema glossary

Noema keeps separate records of reusable knowledge, the route chosen for a goal, each execution of that route, and the judgment about its results. Later work can draw on that knowledge and trace each conclusion back to its evidence.

## Knowledge and routes

A **component** is a reusable piece of knowledge defined by what it promises to deliver, when it applies, and what must be verified. The same component can form an entire route or serve as a step in another route.

A **claim** is a statement a component makes that requires verification within a specified scope. A claim can specify a verification method, and evidence can cite individual claims.

An **author decision** records the author's choice after comparing existing components at the time of admission to the library. It identifies the revisions compared, the reasons for the choice, the limits of applicability, and any outstanding evidence needs. The decision refers to revisions without changing their contents.

An **implementation** is a concrete way to fulfill one or more component claims, such as a program, a workflow, or a tool invocation. A component can have several implementations.

A **coverage mapping** records which claims of which component revisions a fused implementation takes responsibility for. A single invocation can reference several mappings.

A **goal** specifies the outputs to deliver, the activities that must take place, or the questions to decide, along with the applicable conditions. Requiring a claim to hold and asking whether it holds impose different acceptance criteria.

The **context** consists of the facts, sources, assumptions, and constraints adopted for a particular question. Changing a fixed fact starts a new branch. An open parameter can take different values under the same contract. Earlier execution records remain unchanged.

A **proposition** states that a relation holds for named arguments within a particular scope. Its identity is independent of the method or execution that supports it. Adopting a method does not by itself supply evidence.

A **position** is a named port for something required or supplied in a particular instance. A **binding** identifies the source actually chosen for that position. The same concept can occupy several positions. Using one result twice does not establish that two experiments took place.

A **proposal** describes a candidate sequence of calls found for a goal using the available knowledge. It can also describe a partial contribution when no complete route has yet been found. A complete candidate becomes an executable plan only after selection and checking.

A **plan** is a checked sequence of calls with the components, implementations, input sources, and required checks pinned.

A **project receipt** links the goal of a request to the plans and actual executions for each round. It keeps track of open questions. A new request can branch from an earlier receipt. Rechecking the evidence shows the original judgment alongside an assessment of whether it still applies.

**Search coverage** records the alternatives examined within the search budget and why the search stopped. A qualifying witness can establish existence. Uniqueness requires its own proof.

## Execution and evidence

An **offline knowledge bundle** contains pinned graphs, dependencies, and original materials that can be transferred together. Its manifest lets the receiving workspace verify the contents.

An **execution** is a real or simulated run of a plan. Each run of the same plan has its own records and artifacts.

A **handoff** occurs when execution reaches a question declared in advance. A person or external AI returns the requested work and its justification, or explains why it could not be completed.

A **condition** is an unverified premise on which a conclusion still depends. It propagates along actual data and control dependencies. Exploration can continue as long as the premise remains identified as unverified.

A **material record** describes the source of data, files, or physical objects available for a particular task. It can identify an individual sample or device.

An **object state** can end when a real operation puts the object into a new state. A failed acceptance check cannot undo a change that has already occurred. A simulation branch leaves the real object unchanged.

**Evidence** includes observations, references, check results, and their sources as they relate to a claim. It supports only the scope it actually covers.

A **judgment** states whether the available evidence supports a claim, rules it out, or leaves it undecided within the specified scope.

A **checker** is a program or rule that performs a check.

A **verifier** is a component that checks evidence for a judgment, for example by evaluating measurement uncertainty or checking a sampling certificate. It uses the same revisions, invocations, and output checks as any other component.

A **qualification case** records a check of a component and its implementation against fixed inputs, references, and criteria. A case can pass when the implementation correctly rejects invalid input.
