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
        "request": STRING,
        "respondent": STRING,
        "role": {"enum": ["author", "ai"]},
        "basis": STRING,
        "conditions": STRINGS,
        "value": {},
        "unable": STRING,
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
        **{
            key: {"type": "object", "additionalProperties": STRING} for key in ("inputs", "outputs")
        },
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
    "type": "object",
    "required": ["concept"],
    "additionalProperties": False,
    "properties": {
        **{
            key: STRING
            for key in """concept name hasUnit unitCode quantityKind role subjectType
           subjectInstance subjectResource subjectVariable frame positiveDirection property environment
           geometry protocol resource resourceState valueType encoding requiredComponent requiredGraph
           differentFromPort sameSourceAs""".split()
        },
        "min": {"type": "number"},
        "max": {"type": "number"},
        "requireActivity": {"type": "boolean"},
        "fields": {"type": "array", "items": OBJECT},
    },
}
SUPPLY = {
    "oneOf": [
        PORT_REF,
        {
            **POSITION,
            "properties": {
                **POSITION["properties"],
                "execution": STRING,
                "key": STRING,
                "value": {},
                "parameter": {"type": "boolean"},
                "source": STRING,
            },
            "oneOf": [{"required": ["value"]}, {"required": ["execution", "key"]}],
        },
    ]
}
QUESTION = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "relation": STRING,
        "scope": STRING,
        "arguments": {"type": "object", "additionalProperties": STRING},
        "expect": {"enum": ["pass", "fail"]},
    },
    "required": ["relation", "scope", "arguments"],
}
ACTIVITY = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "name": STRING,
        "component": STRING,
        "graph": STRING,
        "arguments": {"type": "object", "additionalProperties": STRING},
    },
    "required": ["component"],
}
SEARCH = {
    "enum": ["sufficient", "any", "all"],
    "description": "any permits a checked witness, never a claim of uniqueness",
}
OBSERVATION = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "question": STRING,
        "source": STRING,
        "respondent": STRING,
        "role": {"enum": ["author", "ai"]},
        "basis": STRING,
        "conditions": STRINGS,
        "verdict": {"enum": ["pass", "fail"]},
    },
    "required": ["question", "source", "respondent", "role", "basis", "conditions", "verdict"],
}
STEPS = {"type": "array", "uniqueItems": True, "items": {"type": "integer", "minimum": 0}}
ACTIONS = {
    "open-project": (
        "Open the engineering directory and list its task notes. Set foundations=true "
        "to register the bundled verification methods for this project.",
        {"foundations": {"type": "boolean"}},
        [],
    ),
    "export-bundle": (
        "Copy pinned roots, dependencies and materials to a local directory.",
        {"roots": {**STRINGS, "minItems": 1}, "directory": STRING},
        ["roots", "directory"],
    ),
    "import-bundle": (
        "Verify and register a complete local bundle.",
        {"directory": STRING},
        ["directory"],
    ),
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
        "has @type n:Goal with delivery, decision or activity requirements. Project registration "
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
        "verification, optional assertions and execution), or extract from_receipt or from_plan. "
        "Open only the selected fact IRIs and zero-based method or implementation positions.",
        {
            "spec": OBJECT,
            "from_plan": {"oneOf": [STRING, {**STRINGS, "minItems": 1}]},
            "from_receipt": STRING,
            "component": STRING,
            "version": STRING,
            "open_steps": STEPS,
            "open_facts": STRINGS,
            "open_methods": STEPS,
            "open_implementations": STEPS,
        },
        [],
    ),
    "discover": (
        "Find knowledge by output concept, assertion relation or label. Inspect ports, relations, implementation "
        "and evidence gaps. A partial match is not a runnable plan.",
        {
            "output": STRING,
            "query": STRING,
            "relation": STRING,
            "ontology_graphs": STRINGS,
            "limit": POSITIVE,
        },
        [],
    ),
    "draft-goal": (
        "Draft a native goal from required concepts or pinned ports and independently known "
        "supplies. Give repeated positions distinct name IRIs. Supply {concept,value} for actual "
        "JSON, {concept,execution,key} for an earlier delivery or {graph,port} for a named source "
        "contract. Optional pareto selection requires minimize or maximize metric IRIs. "
        "Values are fixed unless parameter=true. Set revises with inherit=true to branch and "
        "supply only changes. Ask decide for a verdict; omit expect when either answer settles "
        "the question. Only adopt independently chosen method revision IRIs. An argument is a "
        "position IRI (defaults to its concept). Activities require a fresh invocation. Review, then publish.",
        {
            "goal": STRING,
            "requires": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "oneOf": [
                        STRING,
                        PORT_REF,
                        {
                            **POSITION,
                            "properties": {**POSITION["properties"], "derivedFromActivity": STRING},
                        },
                    ]
                },
            },
            "available": {"type": "array", "items": SUPPLY},
            "minimize": STRINGS,
            "maximize": STRINGS,
            "selection": {"enum": ["pareto"]},
            "revises": STRING,
            "simulation": {"type": "boolean"},
            "acceptance": STRINGS,
            "inherit": {"type": "boolean"},
            "remove": STRINGS,
            "adopt": STRINGS,
            "adoption_basis": {
                "type": "object",
                "additionalProperties": {
                    "oneOf": [
                        STRING,
                        {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                k: STRING for k in ("source", "reason", "scope", "limits")
                            },
                            "required": ["source", "reason", "scope", "limits"],
                        },
                    ]
                },
            },
            "assumptions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "name": STRING,
                        "source": STRING,
                        "value": {"not": {"type": "null"}},
                    },
                    "required": ["name", "source", "value"],
                },
            },
            "decide": {"type": "array", "items": QUESTION, "uniqueItems": True},
            "activities": {"type": "array", "items": ACTIVITY, "uniqueItems": True},
        },
        ["goal"],
    ),
    "propose": (
        "Search for complete routes and report non-executable partial contributions. "
        "Only an explicitly authorized, conclusive choice can be selected automatically.",
        {**ROUTE_SCOPE, "search": SEARCH},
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
        "Read a receipt by IRI or the latest receipt by task. view=records expands exact inputs, "
        "route, checks and run. current=true rechecks evidence today. Or inspect a graph as JSON-LD.",
        {
            "graph": STRING,
            "receipt": STRING,
            "task": STRING,
            "current": {"type": "boolean"},
            "view": {"enum": ["summary", "records"]},
        },
        [],
    ),
    "blob": (
        "Store a local file or read pinned bytes using the complete urn:noema:blob:sha256:... IRI.",
        {"file": STRING, "ref": {**STRING, "pattern": "^urn:noema:blob:sha256:[a-f0-9]{64}$"}},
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

GOAL_FIELDS = {
    k: v for k, v in ACTIONS["draft-goal"][1].items() if k not in {"goal", "inherit", "revises"}
}
FACTS = {"oneOf": [OBJECT, GOAL_FIELDS["available"]]}
ACTIONS["explore"] = (
    "Explore a partial question without execution. Returns fillable uses, derivable values, "
    "alternative external requirements, conflicts, and conditions requiring execution.",
    {
        **ACTIONS["discover"][1],
        **GOAL_FIELDS,
        "want": GOAL_FIELDS["requires"],
        "given": FACTS,
        "base": STRING,
        "change": FACTS,
        "search_budget": POSITIVE,
        "max_calls": POSITIVE,
        "knowledge_graphs": STRINGS,
        "study": OBJECT,
    },
    [],
)
ACTIONS["advance"] = (
    "Ask a question and automatically plan, check and run applicable work. Use a fresh request key "
    "per change. First send want=[concept IRI] and given={concept IRI: JSON value}. Then send "
    "base=prior receipt IRI and only change={concept IRI: new value}. No intermediate results or "
    "history keys needed. For a verdict use decide, adopt method graph(s) with adoption_basis. "
    "Activities request actual fresh work. Retry identical requests safely.",
    {
        **GOAL_FIELDS,
        **BOUNDS,
        "request": STRING,
        "task": STRING,
        "base": STRING,
        "want": GOAL_FIELDS["requires"],
        "given": FACTS,
        "change": FACTS,
        "candidate": {"type": "array", "items": CALL},
        "study": OBJECT,
        "search": SEARCH,
        "observations": {"type": "array", "items": OBSERVATION, "minItems": 1},
        "project_adoption": {
            "type": "boolean",
            "description": "Explicitly set the project's default method revisions and their justification. An empty adopt resets the default.",
        },
        "answer": ANSWER,
        "observed_action": OBJECT,
        **{
            k: ROUTE_SCOPE[k]
            for k in ("knowledge_graphs", "ontology_graphs", "max_calls", "search_budget")
        },
    },
    ["request"],
)


@cache
def tool_schema(action):
    _, properties, required = ACTIONS[action]
    schema = {
        "type": "object",
        "properties": {
            "project_root": {
                **STRING,
                "description": "Absolute path to the current engineering directory.",
            },
            **properties,
        },
        "required": ["project_root", *required],
        "additionalProperties": False,
    }
    if action in {"blob", "publish"}:
        keys = ("file", "ref") if action == "blob" else ("file", "document")
        schema["oneOf"] = [{"required": [key]} for key in keys]
    if action == "draft-component":
        schema["oneOf"] = [{"required": [key]} for key in ("from_plan", "from_receipt", "spec")]
        schema["if"] = {"required": ["spec"]}
        schema["then"] = {"maxProperties": 2}
    if action == "draft-goal":
        schema["anyOf"] = [
            {"required": [k]} for k in ("requires", "decide", "activities", "revises")
        ]
    if action == "advance":
        schema["dependentRequired"] = {
            key: ["base"]
            for key in ("answer", "observed_action", "change", "remove", "observations")
        }
    if action == "inspect":
        schema["oneOf"] = [{"required": [key]} for key in ("graph", "receipt", "task")] + [
            {"maxProperties": 1}
        ]
    return schema


def validate_request(action, parameters):
    error = next(Draft202012Validator(tool_schema(action)).iter_errors(parameters), None)
    if error:
        raise ValueError(error.message)
