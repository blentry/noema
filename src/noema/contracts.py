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
        "has @type n:Goal and n:requires pointing to an output concept. For a component "
        "use preview=true first, then send review and decision with the same draft. "
        "For component revisions, library_files lists paths relative to the component library.",
        {"file": STRING, "document": DOCUMENT, "kind": KIND, "preview": {"type": "boolean"}, "review": STRING, "decision": DECISION},
        ["kind"],
    ),
    "discover": (
        "Find components by an output concept or label and inspect the matching evidence.",
        {"output": STRING, "query": STRING, "ontology_graphs": STRINGS},
        [],
    ),
    "propose": (
        "Search for candidate call sequences for a published goal.",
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
        "Resume an execution at its saved checkpoint.",
        {
            "plan": STRING,
            "execution": STRING,
            "answer": OBJECT,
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
    return schema


def validate_request(action, parameters):
    error = next(Draft202012Validator(tool_schema(action)).iter_errors(parameters), None)
    if error:
        raise ValueError(error.message)
