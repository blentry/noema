"""Transport parameter shapes shared by the dispatcher and MCP tools."""

from jsonschema import Draft202012Validator
from functools import cache

from .graph_workspace import AUTHOR_CHOICES

STRING = {"type": "string", "minLength": 1}
STRINGS = {"type": "array", "items": STRING, "uniqueItems": True}
OBJECT = {"type": "object"}
POSITIVE = {"type": "integer", "minimum": 1}
DECISION = {
    "type": "object",
    "properties": {
        "author": {**STRING, "description": "Absolute author IRI"},
        "choice": {"enum": list(AUTHOR_CHOICES)},
        "reason": STRING,
        "boundary": STRING,
        "evidence_limits": STRING,
    },
    "required": ["author", "choice", "reason", "boundary", "evidence_limits"],
    "additionalProperties": False,
}
DOCUMENT = {"type": ["object", "array"]}
KIND = {"enum": ["goal", "knowledge", "ontology", "model"]}
BOUNDS = {
    "max_steps": POSITIVE,
    "max_actions": {"type": "integer", "minimum": 0},
    "deadline": STRING,
}
ANSWER = {
    "type": "object",
    "properties": {
        "request": STRING, "respondent": STRING, "role": {"enum": ["author", "ai"]},
        "basis": STRING, "conditions": STRINGS, "value": {}, "unable": STRING,
    },
    "required": ["request", "respondent", "role", "basis", "conditions"],
    "oneOf": [{"required": ["value"]}, {"required": ["unable"]}],
    "additionalProperties": False,
}
ROUTE_SCOPE = {
    "goal": STRING,
    "knowledge_graphs": STRINGS,
    "ontology_graphs": STRINGS,
    "search_budget": POSITIVE,
    "max_calls": POSITIVE,
    "root_goal": STRING,
    "previous_execution": STRING,
}
CALL = {
    "type": "object",
    "properties": {
        **{key: STRING for key in ("component", "graph", "implementation", "implementation_graph")},
        **{key: {"type": "object", "additionalProperties": STRING} for key in ("inputs", "outputs")},
    },
    "required": ["component", "graph"],
    "dependentRequired": {
        "implementation": ["implementation_graph"],
        "implementation_graph": ["implementation"],
    },
    "additionalProperties": False,
}
PORT_REF = {
    "type": "object",
    "properties": {"graph": STRING, "port": STRING, "name": STRING},
    "required": ["graph", "port"],
    "additionalProperties": False,
}
POSITION = {
    "type": "object", "required": ["concept"], "additionalProperties": False,
    "properties": {
        **{key: STRING for key in """concept name hasUnit unitCode quantityKind role subjectType
           subjectInstance subjectResource subjectVariable frame positiveDirection property environment
           geometry protocol resource resourceState valueType encoding requiredComponent requiredGraph
           differentFromPort sameSourceAs""".split()},
        "min": {"type": "number"}, "max": {"type": "number"},
        "requireActivity": {"type": "boolean"}, "fields": {"type": "array", "items": OBJECT},
    },
}
SUPPLY = {"oneOf": [PORT_REF, {**POSITION, "properties": {
    **POSITION["properties"], "execution": STRING, "key": STRING, "value": {},
}, "oneOf": [{"required": ["value"]}, {"required": ["execution", "key"]}]}]}
ACTIONS = {
    "open-project": ("Open the engineering directory and list its task notes.", {}, []),
    "export-bundle": ("Copy pinned roots, dependencies and materials to a local directory.",
                      {"roots": {**STRINGS, "minItems": 1}, "directory": STRING}, ["roots", "directory"]),
    "import-bundle": ("Verify and register a complete local bundle.", {"directory": STRING}, ["directory"]),
    "disposition": (
        "Record the availability of a fixed publication revision.",
        {
            "graph": STRING,
            "state": {"enum": ["active", "unavailable", "withdrawn"]},
            "reason": STRING,
            "request": STRING,
        },
        ["graph", "state", "reason", "request"],
    ),
    "impact": (
        "Trace the direct and transitive use of a published revision.",
        {"graph": STRING},
        ["graph"],
    ),
    "publish": (
        "Publish one JSON-LD named graph. Pass document or an absolute file path. "
        "The outer @id is the revision IRI and @graph contains the nodes. A goal node "
        "has @type n:Goal and n:requires pointing to an output concept. Project registration "
        "does not modify the shared library.",
        {"file": STRING, "document": DOCUMENT, "kind": KIND},
        ["kind"],
    ),
    "admit": (
        "Add a registered revision to the library. Preview first, then submit its review and decision.",
        {"graph": STRING, "preview": {"type": "boolean"}, "review": STRING, "decision": DECISION},
        ["graph"],
    ),
    "deliver": (
        "Materialize the named implementation and its pinned resources. This does not run it.",
        {"graph": STRING, "implementation": STRING, "directory": STRING},
        ["graph", "implementation", "directory"],
    ),
    "draft-component": (
        "Draft reusable knowledge from spec (component, version, inputs, outputs, promise, scope, "
        "verification, optional execution), or extract a checked from_plan into a draft spec.",
        {"spec": OBJECT, "from_plan": STRING, "component": STRING, "version": STRING,
         "open_steps": {"type": "array", "uniqueItems": True,
                        "items": {"type": "integer", "minimum": 0}}}, [],
    ),
    "discover": (
        "Find knowledge by output concept or label. Inspect ports, relations, implementation "
        "and evidence gaps. A partial match is not a runnable plan.",
        {"output": STRING, "query": STRING, "ontology_graphs": STRINGS},
        [],
    ),
    "draft-goal": (
        "Draft a native goal from required concepts or pinned ports and independently known "
        "supplies. Give repeated positions distinct name IRIs. Supply {concept,value} for actual "
        "JSON, {concept,execution,key} for an earlier delivery or {graph,port} for a named source "
        "contract. Optional pareto selection requires minimize or maximize metric IRIs. "
        "Review gaps, then publish the document as goal. Does not publish or execute.",
        {
            "goal": STRING,
            "requires": {"type": "array", "minItems": 1, "items": {"oneOf": [STRING, PORT_REF, POSITION]}},
            "available": {"type": "array", "items": SUPPLY},
            "minimize": STRINGS,
            "maximize": STRINGS,
            "selection": {"enum": ["pareto"]},
            "revises": STRING, "simulation": {"type": "boolean"}, "acceptance": STRINGS,
        },
        ["goal", "requires"],
    ),
    "propose": (
        "Search for complete routes and report non-executable partial contributions. "
        "Only an explicitly authorized, conclusive choice can be selected automatically.",
        ROUTE_SCOPE,
        ["goal"],
    ),
    "check-plan": (
        "Check an ordered sequence of exact revisions and issue a plan on success.",
        {
            **ROUTE_SCOPE,
            "candidate": {"type": "array", "items": CALL},
            "optimality": {"type": "boolean"},
        },
        ["goal", "candidate"],
    ),
    "run": (
        "Execute a ready plan and save its progress.",
        {"plan": STRING, "execution": STRING, "inputs": OBJECT, **BOUNDS},
        ["plan", "execution"],
    ),
    "resume": (
        "Resume a checkpoint. For a declared handoff use its request, an allowed role, "
        "respondent IRI, basis, conditions and either the value or an unable reason.",
        {
            "plan": STRING,
            "execution": STRING,
            "answer": ANSWER,
            "observed_action": OBJECT,
            **BOUNDS,
        },
        ["plan", "execution"],
    ),
    "inspect": (
        "Export a named graph as JSON-LD, or list the workspace graphs.",
        {"graph": STRING},
        [],
    ),
    "blob": (
        "Store a local file or retrieve its pinned bytes.",
        {"file": STRING, "ref": STRING},
        [],
    ),
    "classify": (
        "Check OWL consistency and cache inferred facts.",
        {"graphs": STRINGS, "timeout_seconds": POSITIVE},
        [],
    ),
    "import-model": (
        "Read SysML/KerML JSON interchange and report unmapped properties.",
        {"file": STRING, "model": STRING},
        ["file", "model"],
    ),
    "assess": (
        "Evaluate a fixed evidence case in its published scope.",
        {"case": STRING, "graphs": STRINGS, "ontology_graphs": STRINGS},
        ["case"],
    ),
}


@cache
def tool_schema(action):
    _, properties, required = ACTIONS[action]
    schema = {
        "type": "object",
        "properties": {"project_root": {**STRING, "description": "Absolute path to the current engineering directory."}, **properties},
        "required": ["project_root", *required],
        "additionalProperties": False,
    }
    if action in {"blob", "publish"}:
        keys = ("file", "ref") if action == "blob" else ("file", "document")
        schema["oneOf"] = [{"required": [key]} for key in keys]
    if action == "draft-component":
        schema["oneOf"] = [{"required": [key]} for key in ("from_plan", "spec")]
        schema["dependentRequired"] = {k: ["from_plan"] for k in ("open_steps", "component", "version")}
    return schema


def validate_request(action, parameters):
    error = next(Draft202012Validator(tool_schema(action)).iter_errors(parameters), None)
    if error:
        raise ValueError(error.message)
