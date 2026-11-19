"""Core-owned task views and completion rules, separate from scientific acceptance.

Tasks have immutable inputs and explicit contributions. A completed evaluation
may report a counterexample: completing that task never answers its root goal.
The first consumer is quantity revision; integer research retains its own rules.
"""

from dataclasses import replace
from pathlib import Path
import hashlib

from .planning import operation_record
from .revision_input import FAMILY
from .semantic_session import digest
from .state import Ref, ResearchError

TASK_FAMILY = "research_task_v1"
NONLINEAR_FAMILY = "nonlinear_quantity_v1"


def root_problem(core, state, members):
    progress = core._progress(state)
    for ref, role in members.values():
        if role == "problem" and progress.get(ref, (None,))[0] != "superseded":
            value = core._content(ref)
            if (isinstance(value, dict) and "goal_ref" in value
                    and value.get("method_input", {}).get("family") in {FAMILY, NONLINEAR_FAMILY}):
                return ref
    return None


def material_batches(core, state, root):
    batches = []
    for ref, role in core._members(state).values():
        if role != "semantic_relation":
            continue
        value = core.inspect({"ref": ref.json()})["content"]
        if value["relation_type"] != "research_material_use":
            continue
        participants = {x["role"]: x["ref"] for x in value["participants"]}
        if participants.get("root") == root.json():
            batches.append({**value["payload"], "use_ref": ref.json(),
                            "material_ref": participants["material"]})
    return batches


def _record_and_results(core, contribution):
    if contribution is None:
        return None, []
    details = core.inspect({"ref": contribution.json()})
    record = None
    for ref in details["evidence_refs"]:
        value = core._content(Ref(**ref))
        if isinstance(value, dict) and value.get("role") == "StudyRecord":
            # Coordination uses a read-only projection, not repeated copies of
            # transcripts/source snapshots. The complete record stays at ref.
            fields = ("role", "family", "task_ref", "operation", "input_refs", "budget", "outcome",
                      "retryable", "material_uses", "diagnostics", "open_obligations", "obligation_keys")
            record = {"ref": ref, "content": {k: value[k] for k in fields if k in value}}
            break
    results = [{"ref": p["ref"], "content": core._content(Ref(**p["ref"]))}
               for p in details["content"]["participants"] if p["role"] == "result"]
    return record, results


def task_views(core, state, root):
    progress, tasks = core._progress(state), []
    for ref, role in core._members(state).values():
        if role != "problem":
            continue
        value = core._content(ref)
        if value.get("role") != "ResearchTask" or value.get("root_problem_ref") != root.json():
            continue
        status, contribution = progress[ref]
        record, results = _record_and_results(core, contribution)
        tasks.append({"ref": ref.json(), **value, "status": status,
                      "record": record, "results": results})
    return tasks


def implementation_key():
    root = Path(__file__).parent
    files = sorted(root.glob("*.py")) + sorted(root.glob("worker/src/main/scala/noema/*.scala"))
    return digest([{ "path": str(p.relative_to(root)),
                     "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in files])


def root_view(core, state, members, root):
    record, _ = _record_and_results(core, core._progress(state)[root][1])
    plans = []
    for ref, role in members.values():
        if role == "knowledge":
            item = core._content(ref)
            if isinstance(item, dict) and item.get("role") == "PlanGeneration" and item.get("root_problem_ref") == root.json():
                plans.append({"ref": ref.json(), **item})
    return {"root_ref": root.json(), "batches": material_batches(core, state, root),
            "tasks": task_views(core, state, root), "previous": record,
            "plans": sorted(plans, key=lambda p: p["generation"]), "planning_state_ref": state.json()}


def root_summary(core, state, members):
    root = root_problem(core, state, members)
    if root is None:
        return None
    view = root_view(core, state, members, root)
    status, contribution = core._progress(state)[root]
    _, results = _record_and_results(core, contribution)
    record = view["previous"]["content"] if view["previous"] else {}
    obligations = record.get("open_obligations", [])
    obligation_refs = [ref.json() for ref, role in members.values() if role == "assumption"
                       and core._content(ref).get("role") == "ResearchObligation"
                       and core._content(ref).get("key") in record.get("obligation_keys", [])]
    return {"root_problem_ref": root.json(), "root_status": status,
            "stop_reason": "answered" if status == "answered" else record.get("outcome", {}).get("reason", "not_started"),
            "accepted_result_refs": [r["ref"] for r in results] if status == "answered" else [],
            "open_obligation_refs": obligation_refs,
            "obligations": obligations,
            "plan_generations": view["plans"],
            "routes": [{"ref": t["ref"], "operation": t["operation"],
                        "plan_task_id": t.get("plan_task_id"),
                        "status": "completed" if t["status"] == "answered" else t["status"],
                        "reason": t["reason"],
                        "assessment": t["results"][0]["content"].get("assessment") if t["results"] else None}
                       for t in view["tasks"]],
            "materials": [{k: b[k] for k in ("batch_id", "use", "material_ref", "sha256")}
                          for b in view["batches"]]}


def current_summary(core, state, members):
    result = root_summary(core, state, members)
    if result is not None:
        return result
    from .goal_graph import root_summary as integer_summary
    return integer_summary(core, state, members)


def implements_plan(capability, task):
    contract = task.get("planning_operation")
    if contract is None:
        return task["operation"] != "accept_revision" or capability.method_id == "quantity-task"
    return any(contract == operation_record(capability.method_id, op, capability.version)
               for op in capability.planning_operations if op.operation_id == task["operation"])


def select(core, state, members, methods, budget):
    from .orchestration import _attempt_key, _method_request
    from .quantity_context import prepare as quantity_context

    root = root_problem(core, state, members)
    if root is None or core._progress(state)[root][0] == "answered":
        return None
    view = root_view(core, state, members, root)
    from .revision_method import generation
    root_request = _method_request(core, root, budget["method_timeout_ms"], state)
    current_implementation = implementation_key()
    epoch = generation(root_request.contents["spec"], view["batches"], current_implementation)
    view["generation"] = epoch
    registry = [(method, method.describe()) for method in methods]
    # Ready subproblems are serviced before asking the coordinator for new work.
    # An unknown/transient task does not block other operations indefinitely.
    for task in view["tasks"]:
        if task["status"] != "open" or task["generation"] != epoch:
            continue
        prior = task["record"]["content"] if task["record"] else None
        if prior and (not prior.get("retryable") or budget["method_timeout_ms"] <= prior.get("budget", 0)):
            continue
        request = _method_request(core, Ref(**task["ref"]), budget["method_timeout_ms"], state)
        for method, capability in registry:
            if capability.family != TASK_FAMILY or not implements_plan(capability, task) or not method.ready(request):
                continue
            key = _attempt_key(request, capability, budget)
            if core.db.execute("SELECT 1 FROM attempt_index WHERE input_key=?", (key,)).fetchone() is None:
                return request, method, key
    request = root_request
    if request.family == NONLINEAR_FAMILY:
        view["sources"] = []
        view["known_provenance"] = {}
    else:
        request = quantity_context(core, state, request)
        view["sources"] = request.contents["quantity_search"]["sources"]
        view["known_provenance"] = request.contents["quantity_search"]["training"]
    view["implementation"] = current_implementation
    available = sorted({op for _, cap in registry if cap.family == TASK_FAMILY for op in cap.operations})
    view["available_operations"] = available
    view["planning_operations"] = [
        operation_record(cap.method_id, op, cap.version)
        for method, cap in registry if cap.family == TASK_FAMILY
        for op in cap.planning_operations
        if not hasattr(method, "planning_ready") or method.planning_ready(request, op)
    ]
    # Immutable references already identify their full scientific content. Keep
    # attempt keys small and exclude the coordinator's own waiting record.
    events = {"batches": [b["identity"] for b in view["batches"]],
              "tasks": [{"ref": t["ref"], "status": t["status"],
                         "record": t["record"]["ref"] if t["record"] else None,
                         "results": [r["ref"] for r in t["results"]]} for t in view["tasks"]],
              "sources": [{"ref": s.get("source_ref"),
                           "files": [{k: f[k] for k in ("archive", "path", "sha256")} for f in s["files"]]}
                          for s in view["sources"]], "operations": available,
              "planning_operations": view["planning_operations"],
              "provenance": digest(view["known_provenance"])}
    request = replace(request, contents={**request.contents, "research": view},
                      search_context={"view": digest(events), "implementation": view["implementation"]})
    for method, capability in registry:
        if capability.family == request.family and method.ready(request):
            key = _attempt_key(request, capability, budget)
            if core.db.execute("SELECT 1 FROM attempt_index WHERE input_key=?", (key,)).fetchone() is None:
                return request, method, key
    return None


def validate_task_outcome(core, request, capability, outcome):
    if request.family != TASK_FAMILY:
        if outcome.contribution == "task_completed":
            raise ResearchError("task completion cannot answer a root or a legacy problem")
        return
    task = core._content(request.problem_ref)
    if (task.get("role") != "ResearchTask" or task.get("operation") not in capability.operations
            or not implements_plan(capability, task)):
        raise ResearchError("method does not implement this research task")
    if outcome.contribution not in {"task_completed", "inconclusive"}:
        raise ResearchError("research tasks report completion independently of root acceptance")
    for name, ref in request.refs.items():
        if core._kind(ref) == "knowledge" and request.contents[name] != core._content(ref):
            raise ResearchError("task changed an immutable scientific input")
    records = [d["content"] for d in outcome.declarations if d.get("content", {}).get("role") == "StudyRecord"]
    expected = {k: r.json() for k, r in request.refs.items()}
    if len(records) != 1 or records[0].get("input_refs") != expected or records[0].get("task_ref") != request.problem_ref.json():
        raise ResearchError("task evidence must identify its actual task and immutable inputs")
    if records[0].get("operation") != task["operation"]:
        raise ResearchError("task evidence changes the requested operation")
    if outcome.contribution == "task_completed":
        outputs = [d["content"] for d in outcome.declarations if d.get("local_id") in outcome.result_names]
        if outcome.status != "completed" or len(outputs) != 1 or outputs[0].get("role") != "ResearchTaskResult":
            raise ResearchError("completed task requires a scoped result, including negative conclusions")
        if outputs[0].get("task_ref") != request.problem_ref.json() or outputs[0].get("input_refs") != expected:
            raise ResearchError("task result does not match its inputs")

