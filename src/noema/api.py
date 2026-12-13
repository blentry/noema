"""Native graph operations behind the MCP tools."""

from base64 import b64encode
from functools import partial
import json
from pathlib import Path

from pyoxigraph import Literal, NamedNode, Quad

from . import graph_workspace as ws
from .contracts import ACTIONS, validate_request
from . import file_library, governance, resources
from .library_graph import discover
from .knowledge import n
from .project import open_project, project_id, project_root, project_workspace


def _select(requested, available, label):
    if extra := set(requested) - set(available):
        raise ValueError(f"Unavailable or unpublished {label}: {sorted(extra)}")
    return requested


def _extensions(dataset, p):
    modules = [m["graph"] for m in ws.ontology.modules() if m["role"] != "validation"]
    return _select(
        p.get("ontology_graphs", ()), modules + ws.available_graphs(dataset, "ontology"), "ontology"
    )


def _knowledge(dataset, p, key, *, include_unavailable=False):
    published = ws.published(dataset, "knowledge") + ws.published(dataset, "model")
    available = ws.available_graphs(dataset, "knowledge") + ws.available_graphs(dataset, "model")
    choices = published if include_unavailable else available
    return _select(p.get(key, available), choices, "knowledge graph")


def _route(dataset, directory, p, action):
    from . import route, stages
    from .governance import unavailable_graphs
    from .planning_scope import checked_semantic_scope
    from .reasoning import classify

    goal = p["goal"]
    _select([goal], ws.available_graphs(dataset, "goal"), "goal")
    inactive = unavailable_graphs(dataset)
    read = partial(ws.read_blob, directory)
    stage, handoff = stages.context(
        dataset,
        goal,
        p.get("root_goal"),
        p.get("previous_execution"),
        read=read,
        inactive=inactive,
        executions=ws.project_executions(dataset),
    )
    inherited = {concept: item["source_port"] for concept, item in handoff.items()}
    knowledge = _knowledge(
        dataset, p, "knowledge_graphs", include_unavailable=action == "check-plan"
    )
    port_graphs = {port.graph.value for port in inherited.values() if port is not None}
    ontology_graphs = _extensions(dataset, p)
    if action == "propose":
        roots = {goal, *port_graphs, *knowledge}
        if stage and "root_goal" in stage:
            roots.add(stage["root_goal"])
        semantic_scope = ws.ontology.scope(dataset, roots, ontology_graphs)
        route_graphs = set(knowledge) | set(semantic_scope)
    else:
        scope = checked_semantic_scope(
            dataset,
            goal,
            p["candidate"],
            knowledge_graph_iris=knowledge,
            ontology_graph_iris=ontology_graphs,
            goal_graph_iris=([stage["root_goal"]] if stage and "root_goal" in stage else ()),
            inherited=inherited,
            optimality=p.get("optimality", False),
        )
        if inactive.intersection(scope.required_graphs):
            return {
                "status": "blocked",
                "goal": goal,
                "candidates": [],
                "selected": None,
                "submitted_calls": p["candidate"],
                "near_matches": [{"reason": "unavailable_revision"}],
            }
        semantic_scope = set(scope.graphs)
        route_graphs = set(scope.graphs)
    if inactive.intersection(semantic_scope):
        raise ValueError("The semantic scope pins an unavailable revision")
    semantic = classify(dataset, semantic_scope)
    checking = action == "check-plan"
    if semantic["status"] == "inconsistent":
        result = {
            "status": semantic["status"],
            "goal": goal,
            "candidates": [],
            "selected": None,
            "near_matches": [{"reason": "semantic_" + semantic["status"]}],
            "semantic_check": semantic,
        }
        if checking:
            result.update(submitted_calls=p["candidate"], optimality=p.get("optimality", False))
        return result
    graphs = route_graphs | port_graphs | set(ws.available_graphs(dataset, "assessment"))
    inferred = semantic.get("reasoning_graph")
    if inferred and dataset.contains_named_graph(NamedNode(inferred)):
        graphs.add(inferred)
    options = {
        key: p[key] for key in ("candidate", "optimality", "search_budget", "max_calls") if key in p
    }
    quads, result = (route.check_plan if checking else route.propose)(
        dataset,
        goal,
        graphs,
        stage=stage,
        inherited=inherited,
        load_blob=read,
        semantic_basis=semantic["result_ref"],
        semantic_unknown=semantic["status"] == "unknown",
        **options,
    )
    kind = "plan" if checking else "proposal"
    node = NamedNode(result[kind + "_graph"])
    publication = Quad(node, ws.KIND, Literal(kind), ws.REGISTRY)
    if dataset.contains_named_graph(node):
        if publication not in dataset or ws.fingerprint(
            dataset.quads_for_pattern(None, None, None, node)
        ) != ws.fingerprint(quads):
            raise ValueError(f"{kind} identity conflicts with existing graph {node}")
    else:
        dataset.extend([*quads, publication])
    return {**result, "semantic_check": semantic}


def _handle(dataset, workspace, directory, action, p, library=None):
    if workspace is not None:
        governance.sync_dispositions(dataset, workspace)
    if action in {"export-bundle", "import-bundle"}:
        from .bundle import export_bundle, import_bundle

        bundle_dir = Path(p["directory"])
        if action == "export-bundle":
            return export_bundle(dataset, directory, p["roots"], bundle_dir)
        return import_bundle(dataset, directory, bundle_dir)
    if action == "deliver":
        from .delivery import deliver

        return deliver(dataset, directory, p["graph"], p["implementation"], p["directory"])
    if action == "impact":
        from .governance import impact

        return impact(dataset, p["graph"])
    if action == "disposition":
        _, result = governance.disposition(
            dataset, p["graph"], p["state"], p["reason"], p["request"], workspace=workspace
        )
        if workspace is not None:
            governance.sync_dispositions(dataset, workspace)
        return result
    if action == "blob":
        if "file" in p:
            path = Path(p["file"])
            ref = ws.write_blob(directory, path.read_bytes())
            file_library.remember_name(directory, ref, path.name)
            return {"ref": ref}
        return {
            "ref": p["ref"],
            "data_base64": b64encode(ws.read_blob(directory, p["ref"])).decode(),
        }
    if action == "inspect":
        if "graph" in p:
            return {"document": ws.export_graph(dataset, p["graph"])}
        return {"graphs": sorted(graph.value for graph in dataset.named_graphs())}
    if action == "import-model":
        from .sysml import import_model

        raw = Path(p["file"]).read_bytes()
        quads, report = import_model(json.loads(raw), p["model"])
        model = NamedNode(p["model"])
        source = NamedNode("urn:noema:blob:" + ws.write_blob(directory, raw))
        quads.add(Quad(model, NamedNode("http://www.w3.org/ns/prov#wasDerivedFrom"), source, model))
        quads.add(
            Quad(
                model,
                NamedNode(ws.NAMESPACE + "mappingReport"),
                Literal(
                    json.dumps(report, sort_keys=True, ensure_ascii=False),
                    datatype=NamedNode("http://www.w3.org/1999/02/22-rdf-syntax-ns#JSON"),
                ),
                model,
            )
        )
        return {**ws.publish(dataset, quads, "model"), "report": report}
    if action == "discover":
        return discover(
            dataset,
            **{**p, "ontology_graphs": _extensions(dataset, p)},
            load_blob=partial(ws.read_blob, directory),
        )
    if action == "draft-goal":
        from .goal import draft

        return draft(dataset, **p)
    if action == "draft-component":
        if "from_plan" in p:
            from .extraction import draft
        else:
            from .authoring import draft

        return draft(dataset, **p)
    if action == "admit":
        return file_library.admit(library, dataset, directory, **p)
    if action == "publish":
        from .bundle import blob_refs

        document = p["document"] if "document" in p else json.loads(Path(p["file"]).read_bytes())
        rows = ws.jsonld(document)
        for ref in sorted(blob_refs(rows)):
            ws.read_blob(directory, ref)
        return ws.publish(dataset, rows, p["kind"])
    if action == "classify":
        from .reasoning import classify

        return classify(
            dataset, ws.ontology.scope(dataset, p.get("graphs", ())), p.get("timeout_seconds", 30)
        )
    if action in {"propose", "check-plan"}:
        return _route(dataset, directory, p, action)
    if action == "assess":
        from .assessment import assess

        return assess(
            dataset,
            p["case"],
            _knowledge(dataset, p, "graphs"),
            ontology_graphs=_extensions(dataset, p),
            load_blob=partial(ws.read_blob, directory),
            save_blob=partial(ws.write_blob, directory),
        )
    from . import stages
    from .governance import revoked_prerequisites, unavailable_graphs
    from .workflow import run

    plan = stages.ready_plan(dataset, NamedNode(p["plan"]))
    existing = dataset.contains_named_graph(NamedNode(p["execution"]))
    if action == "resume" and not existing:
        raise ValueError("Unknown execution")
    inactive = unavailable_graphs(dataset)
    revoked = plan.value in inactive
    if not existing and revoked:
        raise ValueError(
            f"The plan pins unavailable revisions: {sorted(revoked_prerequisites(dataset, plan))}"
        )
    inputs = p.get("inputs")
    if not existing or inputs is not None:
        inputs = stages.inputs(
            dataset, plan, inputs, read=partial(ws.read_blob, directory), inactive=inactive
        )
    pins = {q.object.value for q in dataset.quads_for_pattern(plan, n("usesGraph"), None, plan)}
    file_pins = library.entries.keys() & pins if library else set()

    def check_availability():
        if file_pins:
            library.check_execution(file_pins)
        return revoked

    result = run(
        dataset,
        plan,
        p["execution"],
        revoked=check_availability,
        inputs=inputs,
        load_blob=partial(ws.read_blob, directory),
        save_blob=partial(ws.write_blob, directory),
        **{
            key: p[key]
            for key in (
                "answer",
                "max_steps",
                "max_actions",
                "deadline",
                "observed_action",
            )
            if key in p
        },
    )
    if result["status"] == "recheck_required":
        result["unavailable_revisions"] = sorted(revoked_prerequisites(dataset, plan))
    return result


def dispatch(workspace, message, *, library=None):
    action = message.get("action") if isinstance(message, dict) else None
    try:
        if not isinstance(action, str) or action not in ACTIONS:
            raise ValueError("Unknown action")
        parameters = {k: v for k, v in message.items() if k != "action"}
        validate_request(action, parameters)
        root = project_root(parameters.pop("project_root"))
        if action == "open-project":
            return {"action": action, "result": open_project(root)}
        for field in ("file", "directory"):
            if field in parameters and not Path(parameters[field]).is_absolute():
                raise ValueError(f"{field} must be an absolute path")
        workspace = Path(workspace).resolve()
        identifier = project_id(root)
        directory = project_workspace(workspace, identifier)
        with (
            ws.open_workspace(directory, lock_root=workspace) as dataset,
            resources.workspace(workspace, identifier),
        ):
            try:
                root = Path(library).resolve() if library is not None else workspace / "library"
                writing = action == "admit" and not parameters.get("preview")
                # A saved journal and its pinned records remain readable even if
                # the checkout is missing a file or midway through a git switch.
                if (
                    action == "inspect"
                    and "graph" in parameters
                    and dataset.contains_named_graph(NamedNode(parameters["graph"]))
                ):
                    result = _handle(dataset, workspace, directory, action, parameters)
                else:
                    with file_library.locked_library(root, writing=writing) as catalog:
                        catalog.synchronize(dataset, directory)
                        result = _handle(dataset, workspace, directory, action, parameters, catalog)
            finally:
                del dataset
        return {"action": action, "result": result}
    except (OSError, ValueError, SyntaxError, KeyError, TypeError, RuntimeError) as error:
        return {
            "action": action,
            "error": {
                "code": "environment" if isinstance(error, OSError) else "invalid_request",
                "message": str(error),
            },
        }
