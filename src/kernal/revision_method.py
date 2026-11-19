"""Bounded, obligation-driven research coordination; scientific work is delegated.

The coordinator only proposes tasks and consumes their scoped results. A task
graph records actual reasons and dependencies, not a proof that the root holds.
"""

from copy import deepcopy
from dataclasses import replace
from itertools import combinations

from .methods import MethodCapability, MethodOutcome
from .planning import PLAN_SCHEMA, validate_generation
from .quantity_math import parse_exact
from .quantity_provenance import merge_provenance
from .research_tasks import TASK_FAMILY, implementation_key
from .revision_input import FAMILY
from .semantic_session import digest
from .state import Ref, ResearchError


def generation(spec, batches, implementation):
    return digest({"target": spec, "development": [b["identity"] for b in batches if b["use"] == "development"],
                   "implementation": implementation})


def task_key(operation, refs, config, epoch):
    return digest({"operation": operation, "refs": refs, "config": config, "generation": epoch})


def task_result(task):
    return task["results"][0] if task.get("results") else None


FIT_CRITERIA = ("development_square_loss", "development_max_abs_residual")


def fit_operations(view):
    """Order development work by criterion. Only a checked affine fit has a consumer."""
    eligible = [op for op in view["planning_operations"]
                if "affine_fit" in op["produces"]
                and set(op["required_inputs"]) <= {"development", "spec"}
                and set(FIT_CRITERIA).intersection(op["handles_obligations"])]
    return sorted(eligible, key=lambda op: min(i for i, c in enumerate(FIT_CRITERIA)
                                              if c in op["handles_obligations"]))


def criterion_tradeoffs(candidates):
    tradeoffs = []
    comparable = [c for c in candidates if c["assessment"] == "supported" and c["development_criteria"]]
    for left, right in combinations(comparable, 2):
        a, b = left["development_criteria"], right["development_criteria"]
        loss = parse_exact(a["square_loss"]) - parse_exact(b["square_loss"])
        residual = parse_exact(a["max_abs_residual"]) - parse_exact(b["max_abs_residual"])
        if loss * residual < 0:
            tradeoffs.append({"lower_square_loss_ref": (left if loss < 0 else right)["candidate_ref"],
                              "lower_max_abs_residual_ref": (left if residual < 0 else right)["candidate_ref"]})
    return tradeoffs


def criterion_plan(request, operations, outcome):
    view = request.contents["research"]
    record = next(d["content"] for d in outcome.declarations if d["local_id"] == "revision_record")
    state = view["planning_state_ref"]
    parent = view["plans"][-1] if view["plans"] else None

    def node(node_id, operation, *dependencies):
        return {"id": node_id, "kind": "task", "operation_id": operation, "depends_on": list(dependencies)}

    nodes = [node("development", "prepare_development"), node("discovery", "discover_models"),
             node("existing_model", "diagnose_model", "development", "discovery")]
    alternatives = ["existing_model"]
    for op in operations:
        fit_id = op["task_id"]
        nodes.append({**op, **node(fit_id, op["operation_id"], "development")})
        checked_id = "materialize:" + fit_id
        nodes.append(node(checked_id, "materialize_model", fit_id, "development"))
        alternatives.append(checked_id)
    nodes.extend([
        {"id": "candidate_generation", "kind": "any_of", "members": alternatives},
        node("freeze", "frozen_candidate_selection", "candidate_generation"),
        {**node("history", "evaluate_history", "freeze"), "when": "retained_samples_require_recheck"},
        node("holdout", "evaluate_holdout", "freeze"),
        node("acceptance", "accept_revision", "holdout", "history"),
        {"id": "root_goal", "kind": "all_of", "members": ["development", "acceptance"]},
    ])
    candidates, evaluations = [], []
    for task in view["tasks"]:
        if task["generation"] != record["generation"] or task.get("planning_operation"):
            continue
        result = task_result(task)
        if task["operation"] in {"diagnose_model", "materialize_model"} and result:
            value = result["content"]["value"]
            if value.get("candidate_key"):
                candidates.append({"candidate_ref": result["ref"], "task_ref": task["ref"],
                                   "assessment": result["content"]["assessment"],
                                   "formation_criterion": value.get("formation_criterion"),
                                   "development_criteria": value.get("development_criteria", {}),
                                   "development_assessment": value["development_check"]["assessment"]})
        if task["operation"] in {"evaluate_holdout", "evaluate_history"}:
            evaluations.append({"operation": task["operation"], "task_ref": task["ref"],
                                "candidate_ref": task["method_input"]["refs"]["candidate"],
                                "assessment": result["content"]["assessment"] if result else "pending"})
    proposed = next((d for d in outcome.declarations if d["local_id"] == "task"), None)
    decision = {"reason": record.get("decision", outcome.reason)}
    if proposed:
        decision["operation"] = proposed["content"]["operation"]
        if "plan_task_id" in proposed["content"]:
            decision["plan_task_id"] = proposed["content"]["plan_task_id"]
        elif decision["operation"] in {"evaluate_history", "evaluate_holdout"}:
            decision["frozen_candidate_ref"] = proposed["method_input"]["refs"]["candidate"]
    plan = {
        "role": "PlanGeneration", "schema": PLAN_SCHEMA, "root_problem_ref": request.problem_ref.json(),
        "generation": parent["generation"] + 1 if parent else 1, "parent_ref": parent["ref"] if parent else None,
        "input_state_ref": state, "published_state_ref": {**state, "revision": state["revision"] + 1},
        "registry_key": digest(view["planning_operations"]), "nodes": nodes, "decision": decision,
        "candidates": candidates, "evaluations": evaluations, "criteria": list(FIT_CRITERIA),
        "development_tradeoffs": criterion_tradeoffs(candidates),
        "selection_policy": "prefer_development_tolerance_for_fresh_evaluation",
        "open_obligations": record["open_obligations"],
    }
    validate_generation(plan)
    return plan


class _Proposal(Exception):
    def __init__(self, declarations, reason, imported):
        self.declarations, self.reason, self.imported = declarations, reason, imported


class ModelRevisionMethod:
    def describe(self):
        return MethodCapability("model-revision", "1+" + implementation_key(), FAMILY,
            "forward affine revision with finite material claims", ("coordinate", "accept"),
            ("frozen target and explicit evidence protocol",),
            ("task_proposed", "waiting", "answered"), ("method_support", "empirical_support"),
            ("bounded task repertoire", "no universal planning or physical truth inference"))

    def ready(self, request):
        return request.family == FAMILY

    def handle(self, request):
        operations = fit_operations(request.contents["research"])
        outcome = self._coordinate(request, operations)
        plan = criterion_plan(request, operations, outcome)
        return replace(outcome, declarations=(*outcome.declarations,
            {"local_id": "plan_generation", "kind": "knowledge", "content": plan}))

    def _coordinate(self, request, operations):
        view, spec = request.contents["research"], request.contents["spec"]
        epoch = generation(spec, view["batches"], view["implementation"])
        tasks = {t["key"]: t for t in view["tasks"]}
        # A fit provider can use the same operation name as an evaluator.
        # Scientific consumers identify fit proposals by their immutable bindings.
        active = [t for t in view["tasks"] if t["generation"] == epoch and not t.get("planning_operation")]
        record = {"role": "StudyRecord", "family": FAMILY, "schema": 1,
                  "root_problem_ref": request.problem_ref.json(), "generation": epoch,
                  "input_refs": {k: r.json() for k, r in request.refs.items()},
                  "goal": spec["goal"], "problem_world": spec["problem_world"],
                  "target": spec["quantity"], "open_obligations": [],
                  "interpretation_scope": "caller-supplied structured target; not a proof of natural-language interpretation"}
        obligations = record["open_obligations"]

        def missing(kind, category="internal_research_or_authoring", detail=None):
            item = {"kind": kind, "category": category, "assessment": "unknown"}
            if detail is not None:
                item["detail"] = detail
            if item not in obligations:
                obligations.append(item)

        def ensure(operation, reason, refs=None, config=None, batches=(), source=None, contract=None):
            bindings = {"spec": request.refs["spec"].json(), **(refs or {})}
            data = deepcopy(config or {})
            if contract:
                data["planning_operation"] = contract
            if batches:
                data["batches"] = []
                for index, batch in enumerate(batches):
                    name = "material_" + str(index)
                    bindings[name] = batch["material_ref"]
                    data["batches"].append({**deepcopy(batch), "binding": name})
            if source is not None:
                data["source"] = deepcopy(source)
                if source.get("source_ref"):
                    bindings["source"] = source["source_ref"]
            key = task_key(operation, bindings, data, epoch)
            if key in tasks:
                task = tasks[key]
                if task_result(task):
                    return task
                if task.get("record"):
                    r = task["record"]["content"]
                    missing("task_execution_incomplete" if r.get("retryable") else "task_precondition_open",
                            detail={"task_ref": task["ref"], "operation": operation,
                                    "reason": r["outcome"]["reason"], "retryable": r.get("retryable", False)})
                else:
                    missing("task_not_ready", detail={"task_ref": task["ref"], "operation": operation})
                return None
            if operation not in view["available_operations"]:
                missing("method_capability_missing", detail=operation)
                return None
            imported = []
            if source is not None and source.get("source_ref"):
                imported = [Ref(**r) for r in [source["source_ref"],
                    *source.get("judgment_refs", []), *source.get("evidence_refs", [])]]
            content = {"role": "ResearchTask", "schema": 1, "root_problem_ref": request.problem_ref.json(),
                       "operation": operation, "key": key, "generation": epoch, "reason": reason}
            if contract:
                content.update(planning_operation=contract, plan_task_id=contract["task_id"])
            declarations = [
                {"local_id": "task_input", "kind": "knowledge", "content": {"role": "ResearchTaskInput", **data}},
                {"local_id": "task", "kind": "problem", "content": content,
                 "method_input": {"family": TASK_FAMILY,
                                  "refs": {**bindings, "input": {"local_id": "task_input"},
                                           "interpretation": {"local_id": "task_interpretation"}}, "assumption_refs": []}},
                {"local_id": "task_interpretation", "kind": "semantic_relation",
                 "relation_type": "operational_definition", "explanation": "This task contributes to the unchanged target under its declared operation.",
                 "participants": [{"role": "problem", "ref": {"local_id": "task"}},
                                  {"role": "spec", "ref": request.refs["spec"].json()}]},
                {"local_id": "task_dependency", "kind": "process_link", "relation_type": "research_task_for",
                 "explanation": reason, "content": {"operation": operation, "generation": epoch},
                 "basis_refs": [{"local_id": "revision_record"}],
                 "participants": [{"role": "root", "ref": request.problem_ref.json()},
                                  {"role": "task", "ref": {"local_id": "task"}}]
                                  + [{"role": name, "ref": ref} for name, ref in (refs or {}).items()]},
            ]
            if contract is None and operation in {"evaluate_holdout", "evaluate_history"}:
                declarations.append({"local_id": "candidate_selection", "kind": "semantic_relation",
                    "relation_type": "frozen_candidate_selection", "explanation": "Candidate is fixed before final material is read.",
                    "basis_refs": [{"local_id": "revision_record"}],
                    "participants": [{"role": "candidate", "ref": bindings["candidate"]},
                                     {"role": "evaluation_task", "ref": {"local_id": "task"}}]})
            raise _Proposal(declarations, reason, imported)

        def result(task):
            return task_result(task) if task else None

        def wait(reason):
            return self._outcome(request, record, "inconclusive", reason)

        try:
            dev_batches = [b for b in view["batches"] if b["use"] == "development"]
            if not dev_batches:
                missing("development_material_required", "material_missing")
                return wait("waiting_for_development_material")
            prepared_task = ensure("prepare_development", "Interpret development material and method premises.", batches=dev_batches)
            prepared = result(prepared_task)
            if prepared is None:
                return wait("development_interpretation_incomplete")
            if prepared["content"]["assessment"] != "supported":
                for gap in prepared["content"]["value"].get("obligations", []):
                    missing(gap, "material_missing")
                return wait("development_preconditions_open")
            dev_ref = prepared["ref"]

            # Read only already recorded usage. The coordinator never sees raw
            # final observations, nor can it hand them to an estimator.
            exposed, feedback_by_identity = set(), {}
            for task in view["tasks"]:
                if (not task.get("planning_operation") and task["operation"] in {"evaluate_holdout", "evaluate_history"}
                        and task.get("record")):
                    for use in task["record"]["content"].get("material_uses", []):
                        exposed.add(use["identity"])
                        feedback_by_identity.setdefault(use["identity"], use)
            feedback_uses = list(feedback_by_identity.values())
            feedback = {"training_observation_ids": sorted({i for u in feedback_uses for i in u["observation_ids"]}),
                        "training_material_sha256": sorted({u["sha256"] for u in feedback_uses}),
                        "material_uses": [{**u, "use": "prior_evaluation_feedback"} for u in feedback_uses]}
            final_batches = [b for b in view["batches"] if b["use"] == "final_validation"]
            required = [b["identity"] for b in final_batches]

            # Finished acceptance is checked first so new input cannot cause a
            # successful child result to be confused with a successful old root.
            for task in active:
                r = result(task)
                if task["operation"] == "accept_revision" and r and r["content"]["assessment"] == "supported":
                    accepted = r["content"]["value"]
                    if sorted(accepted["required_batches"]) == sorted(required) and accepted["target_key"] == digest(spec):
                        record["accepted_task_ref"] = task["ref"]
                        record["accepted_task_result_ref"] = r["ref"]
                        record["acceptance"] = accepted["acceptance"]
                        return self._outcome(request, record, "answered", "revision_target_accepted", accepted["model"])

            supported = [t for t in active if t["operation"] in {"diagnose_model", "materialize_model"}
                         and result(t) and result(t)["content"]["assessment"] == "supported"]
            supported.sort(key=lambda t: result(t)["content"]["value"]["development_check"]["assessment"] != "supported")

            def form_candidates():
                if not operations:
                    missing("method_capability_missing", detail={"produces": "affine_fit", "criteria": list(FIT_CRITERIA)})
                for op in operations:
                    criteria = [c for c in FIT_CRITERIA if c in op["handles_obligations"]]
                    formed = ensure(op["operation_id"], "Propose a development fit for " + ", ".join(criteria) + ".",
                                    {"development": dev_ref}, contract=op)
                    fit = result(formed)
                    if fit and fit["content"]["assessment"] == "supported":
                        ensure("materialize_model", "Independently check the fit and its native model before evaluation.",
                               {"development": dev_ref, "fit": fit["ref"]}, {"known_provenance": view["known_provenance"]})
                    elif fit:
                        missing(fit["content"]["reason"], detail={"operation": op["task_id"], "task_ref": formed["ref"]})

            # Once construction has begun, finish the available development comparisons
            # before spending a fresh holdout. A qualified existing model can skip fitting.
            if any(t["operation"] == "materialize_model" for t in supported):
                form_candidates()
            waiting_for_final = False
            for task in supported:
                candidate_result = result(task)
                c = candidate_result["content"]["value"]
                key = c["candidate_key"]
                # Any existing completed holdout for this exact candidate can be
                # resumed through acceptance, without demanding a second holdout.
                completed = [t for t in active if t["operation"] == "evaluate_holdout" and result(t)
                             and result(t)["content"]["value"].get("candidate_ref") == candidate_result["ref"]]
                accepted_holdout = next((t for t in completed if result(t)["content"]["assessment"] == "supported"
                    and set(result(t)["content"]["value"]["batch_identities"]) <= set(required)), None)
                if accepted_holdout:
                    evaluated = result(accepted_holdout)
                    others = [b for b in final_batches if b["identity"] not in evaluated["content"]["value"]["batch_identities"]]
                    refs = {"candidate": candidate_result["ref"], "holdout": evaluated["ref"]}
                    if others:
                        historical = ensure("evaluate_history", "Recheck all retained sample requirements for this candidate.",
                            {"candidate": candidate_result["ref"]}, {"feedback": {}}, batches=others)
                        hr = result(historical)
                        if not hr or hr["content"]["assessment"] != "supported":
                            if hr:
                                missing(hr["content"]["reason"], detail={"task_ref": historical["ref"]})
                            continue
                        refs["history"] = hr["ref"]
                    checked = ensure("accept_revision", "Independently check original target, native model and scoped evaluations.",
                                     refs, {"required_batches": required})
                    if result(checked) and result(checked)["content"]["assessment"] != "supported":
                        missing(result(checked)["content"]["reason"], detail={"task_ref": checked["ref"]})
                    continue
                if completed:
                    # A failed fixed candidate is not made acceptable by adding
                    # an easier fresh batch. Its exact previous obligations stay.
                    missing("candidate_evaluation_not_accepted", detail={"candidate_key": key})
                    continue
                lineage = merge_provenance(c["candidate"]["reuse_contract"], feedback)
                known_ids = set(lineage["training_observation_ids"])
                known_sha = set(lineage["training_material_sha256"])
                for use in lineage.get("evaluation_uses", []):
                    known_ids.update(use.get("observation_ids", []))
                    known_sha.add(use.get("sha256"))
                fresh = [b for b in final_batches if b["identity"] not in exposed
                         and b["sha256"] not in known_sha
                         and not known_ids.intersection(b["observation_ids"])
                         and b["metadata"].get("used_for_model_building") is False
                         and b["metadata"].get("purpose") == "validation"]
                old = [b for b in final_batches if b not in fresh]
                if old:
                    historical = ensure("evaluate_history", "Investigate retained sample requirements before consuming a new holdout.",
                        {"candidate": candidate_result["ref"]}, {"feedback": {}}, batches=old)
                    hr = result(historical)
                    if not hr or hr["content"]["assessment"] != "supported":
                        if hr:
                            missing(hr["content"]["reason"], detail={"task_ref": historical["ref"]})
                        continue
                if not fresh:
                    waiting_for_final = True
                    continue
                ensure("evaluate_holdout", "Evaluate a frozen candidate on previously unused final material.",
                    {"candidate": candidate_result["ref"]}, {"feedback": feedback}, batches=fresh)

            # Existing sources receive an opportunity first, but an unknown or
            # inapplicable source does not prevent other research methods.
            discoveries = []
            discovery_opportunities = []
            for source in view["sources"]:
                offset = 0
                while True:
                    bindings = {"spec": request.refs["spec"].json()}
                    if source.get("source_ref"):
                        bindings["source"] = source["source_ref"]
                    config = {"offset": offset, "source": source}
                    key = task_key("discover_models", bindings, config, epoch)
                    t = tasks.get(key)
                    r = result(t)
                    if r is None:
                        if t is None:
                            discovery_opportunities.append((source, offset))
                        break
                    discoveries.append(r)
                    page = r["content"]["value"]
                    if page["complete"]:
                        break
                    offset = page["next_offset"]
            for discovery in discoveries:
                for index in range(len(discovery["content"]["value"]["candidates"])):
                    ensure("diagnose_model", "Check an existing model's applicability and development residuals.",
                        {"development": dev_ref, "discovery": discovery["ref"]},
                        {"candidate_index": index, "known_provenance": view["known_provenance"]})
            if not supported and discovery_opportunities:
                source, offset = discovery_opportunities[0]
                ensure("discover_models", "Discover native models without inheriting their previous completion states.",
                       config={"offset": offset}, source=source)

            if waiting_for_final:
                missing("fresh_final_validation_required", "material_missing")
                return wait("waiting_for_fresh_validation")

            form_candidates()
            if not obligations:
                missing("supported_research_opportunities_exhausted")
            return wait("research_obligations_open")
        except _Proposal as proposal:
            record["outcome"] = {"operation_status": "completed", "contribution": "inconclusive",
                                 "method_result": "task_proposed", "reason": "research_task_proposed"}
            record["decision"] = proposal.reason
            return MethodOutcome("completed", "inconclusive", proposal.reason,
                ({"local_id": "revision_record", "kind": "evidence", "content": record}, *proposal.declarations),
                evidence_names=("revision_record",), reason="research_task_proposed",
                imported_refs=tuple(dict.fromkeys(proposal.imported)))

    def _outcome(self, request, record, contribution, reason, model=None):
        record["outcome"] = {"operation_status": "completed", "contribution": contribution,
                             "method_result": "supported" if model else "unknown", "reason": reason}
        declarations = [{"local_id": "revision_record", "kind": "evidence", "content": record}]
        record["obligation_keys"] = []
        for i, obligation in enumerate(record["open_obligations"]):
            key = digest({"root": request.problem_ref.json(), "generation": record["generation"], **obligation})
            record["obligation_keys"].append(key)
            declarations.append({"local_id": "obligation_" + str(i), "kind": "assumption",
                "content": {"role": "ResearchObligation", "root_problem_ref": request.problem_ref.json(),
                            "key": key, **obligation}})
        if model is not None:
            declarations.extend([
                {"local_id": "accepted_model", "kind": "knowledge", "content": model},
                {"local_id": "root_judgment", "kind": "judgment", "target_ref": {"local_id": "accepted_model"},
                 "assessment": "supported", "claim": "The original finite-material target under its recorded interpretation and evidence requirements.",
                 "basis_refs": [{"local_id": "revision_record"}, record["accepted_task_result_ref"]],
                 "content": {"basis_types": model["basis_types"], "scope": model["support_scope"]}},
                {"local_id": "accepted_from_tasks", "kind": "semantic_relation", "relation_type": "checked_model_revision",
                 "explanation": "Scoped task results support a new judgment for the original research goal.",
                 "basis_refs": [{"local_id": "revision_record"}],
                 "participants": [{"role": "root", "ref": request.problem_ref.json()},
                                  {"role": "acceptance", "ref": record["accepted_task_result_ref"]},
                                  {"role": "model", "ref": {"local_id": "accepted_model"}}]},
            ])
        return MethodOutcome("completed", contribution, reason.replace("_", " "), tuple(declarations),
            ("accepted_model",) if model else (), ("revision_record",), ("root_judgment",) if model else (), reason=reason)


def validate_outcome(core, request, capability, outcome):
    if request.family != FAMILY:
        return
    if capability.method_id != "model-revision" or request.contents["spec"] != core._content(request.refs["spec"]):
        raise ResearchError("revision contribution changes its saved target")
    allowed = set()
    for s in request.contents["research"]["sources"]:
        allowed.update(Ref(**r) for r in [*([s["source_ref"]] if s.get("source_ref") else []),
                                        *s.get("judgment_refs", []), *s.get("evidence_refs", [])])
    if not set(outcome.imported_refs) <= allowed:
        raise ResearchError("revision import is outside the current research view")
    if outcome.contribution != "answered":
        return
    records = [d["content"] for d in outcome.declarations if d.get("content", {}).get("role") == "StudyRecord"]
    if len(records) != 1:
        raise ResearchError("revision answer requires one scoped record")
    r = records[0]
    task = next((t for t in request.contents["research"]["tasks"] if t["ref"] == r.get("accepted_task_ref")), None)
    result = task_result(task) if task else None
    if (not task or task.get("planning_operation") or task["operation"] != "accept_revision"
            or task["status"] != "answered" or not result or result["ref"] != r.get("accepted_task_result_ref")):
        raise ResearchError("root completion requires an independent acceptance task")
    value = result["content"]["value"]
    batches = [b["identity"] for b in request.contents["research"]["batches"] if b["use"] == "final_validation"]
    requirements = {"interpretation", "context", "domain", "mathematics", "requirements", "evidence", "final_native",
                    "finite_requirements", "fresh_holdout", "all_current_materials"}
    if (result["content"]["assessment"] != "supported" or value.get("target_key") != digest(request.contents["spec"])
            or sorted(value.get("required_batches", [])) != sorted(batches)
            or set(value.get("acceptance", {})) != requirements
            or not all(v is True for v in value["acceptance"].values())):
        raise ResearchError("root answer lacks current target and material acceptance")
    models = [d["content"] for d in outcome.declarations if d.get("local_id") in outcome.result_names]
    if models != [value["model"]] or r.get("open_obligations"):
        raise ResearchError("root answer changes the checked model or leaves obligations open")
