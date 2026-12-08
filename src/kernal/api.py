"""Native graph operations used by both local transports."""

from base64 import b64encode
from functools import partial
import json
from pathlib import Path

from pyoxigraph import Literal, NamedNode, Quad

from . import graph_workspace as ws
from .contracts import ACTIONS, validate_request
from .library_graph import discover, related


def _ontology_scope(dataset):
    return [
        m["graph"] for m in ws.ontology.modules() if m["id"] != "noema-shapes"
    ] + ws.available_graphs(dataset, "ontology")


def _handle(dataset, directory, base, action, p):
    if action == "impact":
        from .governance import impact

        return impact(dataset, p["graph"])
    if action == "disposition":
        from .governance import disposition

        _, result = disposition(dataset, p["graph"], p["state"], p["reason"], p["request"])
        return result
    if action == "blob":
        if "file" in p:
            return {"ref": ws.write_blob(directory, (base / p["file"]).read_bytes())}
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

        raw = (base / p["file"]).read_bytes()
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
        return discover(dataset, **p)
    if action == "publish":
        document = p["document"] if "document" in p else json.loads((base / p["file"]).read_bytes())
        quads = ws.jsonld(document)
        candidates = related(dataset, quads) if p["kind"] == "knowledge" else []
        result = ws.publish(dataset, quads, p["kind"], preview=p.get("preview", False))
        return {**result, "reuse_candidates": candidates}
    if action == "classify":
        from .reasoning import classify

        return classify(
            dataset,
            ws.ontology.import_closure(p.get("graphs", _ontology_scope(dataset))),
            p.get("timeout_seconds", 30),
        )
    if action == "plan":
        from .reasoning import classify
        from .route import plan

        goal = p["goal"]
        if goal not in ws.available_graphs(dataset, "goal"):
            raise ValueError(f"Unknown published goal graph {goal}")
        installed = [m["graph"] for m in ws.ontology.modules() if m["id"] != "noema-shapes"]
        registered = ws.available_graphs(dataset, "ontology")
        selected = p.get("ontology_graphs", registered)
        if set(selected) - set(registered + installed):
            raise ValueError("Ontology scope contains an unpublished module")
        extensions = sorted(set(installed + selected))
        semantic = classify(dataset, [*extensions, goal])
        if semantic["status"] != "consistent":
            return {"status": semantic["status"], "semantic_check": semantic}
        available = ws.available_graphs(dataset, "knowledge") + ws.available_graphs(
            dataset, "model"
        )
        knowledge = p.get("knowledge_graphs", available)
        if set(knowledge) - set(available):
            raise ValueError("Knowledge scope contains an unpublished graph")
        graphs = [*knowledge, *extensions, *ws.available_graphs(dataset, "assessment")]
        inferred = semantic["reasoning_graph"]
        if dataset.contains_named_graph(NamedNode(inferred)):
            graphs.append(inferred)
        options = {key: p[key] for key in ("choice", "search_budget") if key in p}
        route, result = plan(
            dataset,
            goal,
            graphs,
            semantic_basis=semantic["result_ref"],
            load_blob=partial(ws.read_blob, directory),
            **options,
        )
        node = NamedNode(result["plan_graph"])
        route.add(
            Quad(
                node,
                NamedNode(ws.NAMESPACE + "ontologyScope"),
                Literal(ws.ontology.fingerprint()),
                node,
            )
        )
        route.add(Quad(node, NamedNode(ws.NAMESPACE + "usesGraph"), NamedNode(goal), node))
        if dataset.contains_named_graph(node):
            stored = dataset.quads_for_pattern(None, None, None, node)
            if ws.fingerprint(stored) != ws.fingerprint(route):
                raise ValueError("Plan identity conflicts with existing graph")
        else:
            dataset.extend([*route, Quad(node, ws.KIND, Literal("plan"), ws.REGISTRY)])
        return {**result, "semantic_check": semantic}
    if action == "assess":
        from .assessment import assess

        return assess(
            dataset,
            p["case"],
            p.get("graphs", ws.available_graphs(dataset, "knowledge")),
            load_blob=partial(ws.read_blob, directory),
            save_blob=partial(ws.write_blob, directory),
        )
    from .workflow import run

    plan = NamedNode(p["plan"])
    if (
        Quad(plan, ws.KIND, Literal("plan"), ws.REGISTRY) not in dataset
        or Quad(plan, ws.TYPE, NamedNode(ws.NAMESPACE + "Plan"), plan) not in dataset
        or Quad(plan, NamedNode(ws.NAMESPACE + "status"), NamedNode(ws.NAMESPACE + "ready"), plan)
        not in dataset
    ):
        raise ValueError("A ready plan is required")
    if action == "resume" and not dataset.contains_named_graph(NamedNode(p["execution"])):
        raise ValueError("Unknown execution")
    if not dataset.contains_named_graph(NamedNode(p["execution"])):
        from .governance import unavailable

        if plan.value in unavailable(dataset):
            raise ValueError("The plan pins an unavailable revision")
    return run(
        dataset,
        plan,
        p["execution"],
        load_blob=partial(ws.read_blob, directory),
        save_blob=partial(ws.write_blob, directory),
        **{
            key: p[key]
            for key in (
                "inputs",
                "answer",
                "max_steps",
                "max_actions",
                "deadline",
                "observed_action",
            )
            if key in p
        },
    )


def dispatch(workspace, message, base_dir=None):
    action = message.get("action") if isinstance(message, dict) else None
    try:
        if not isinstance(action, str) or action not in ACTIONS:
            raise ValueError("Unknown action")
        parameters = {k: v for k, v in message.items() if k != "action"}
        validate_request(action, parameters)
        directory = Path(workspace).resolve()
        with ws.open_workspace(directory) as dataset:
            try:
                result = _handle(dataset, directory, Path(base_dir or "."), action, parameters)
            finally:
                del dataset
        return {"action": action, "result": result}
    except (OSError, ValueError, SyntaxError, KeyError, RuntimeError) as error:
        return {
            "action": action,
            "error": {
                "code": "environment" if isinstance(error, OSError) else "invalid_request",
                "message": str(error),
            },
        }
