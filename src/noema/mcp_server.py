"""The local engineering commands over the MCP stdio transport."""

import argparse
import asyncio
import json
from pathlib import Path

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from .api import ACTIONS, dispatch
from .contracts import tool_schema
from .project import shared_workspace


INSTRUCTIONS = """Use Noema when the user requests it, including when they only know what they want
to improve. Call open-project with the absolute engineering directory from the client session.
Supply that project_root on every call. File and bundle arguments use absolute paths. Inspect
the actual project files and relevant Markdown notes in the returned tasks_dir; ask only when
a consequential choice or an ambiguous task cannot be resolved from the project.

At the start of an investigation, before running analyses, use ordinary file tools to create
or update one UTF-8 Markdown note per task in tasks_dir
(e.g. <task-id>.md). Keep the user's intent, project-relative material paths, sourced
requirements, provisional assumptions, decisions, open questions and exact graph/run IDs.
Resume the matching note. Record the latest receipt IRI for that task. Write requested
outputs in the project.

For ordinary questions use explore, advance and inspect. Explore by query, output or relation
to obtain exact IRIs and usage. Supply known facts to distinguish derivable inputs, conflicts
and the separate prerequisites of each alternative. Use usage.inputs for schemas and units.
Examples are fixed evidence. Start with advance(request=<new key>, task=<name>,
want=[final output IRI], given={input IRI: actual JSON value}). Use simulation=true for a
simulation. Ask only for the end result. Noema plans, checks, runs and keeps intermediates.
For the next turn use advance(request=<new key>, base=<preceding receipt IRI>,
change={input IRI: changed value}). Include only changes. Add decide or an additional want
if the question grows. No manually chosen history keys, intermediate targets, call lists or
repeated unchanged inputs are required. Retry identical requests using the same request key.
Use inspect(task=<name>) to find the latest receipt, inspect(receipt=...,view='records')
for rounds with their drafts, proposals, plans and actual runs. Use current=true to recheck
support. The summary lists plans and executions. Search coverage is separate from acceptance.
Use search='any' only when the user accepts any independently verified witness. For a finite
study, state scenarios, a named choice, options, measurable outputs and the observations
available before each choice. Compare shared, per_scenario and adjustable results separately.
Answer open questions using the same base. A partial receipt leaves the main question open.
Use activities only when fresh work is explicitly requested. Do not authorize unrequested
physical operations or external writes. For a verdict use decide with relation, scope and
named argument IRIs. Justify the exact method graphs in adopt using adoption_basis keyed by
graph. A branch inherits the adoption. Set project_adoption only for a project-wide convention.
Answer an open condition using base and observations with its exact question id, verdict,
respondent, role, source, basis and conditions. AI observations stay conditional.
Omit expect if a verified negative outcome is also a valid answer. Never invent a
threshold or infer input units from a consumer. Report evidence limits and unresolved issues.

Use discover before authoring. Compare claims, scope, port facets, relations and evidence.
Reuse a matching revision or add an implementation. Split a contribution only when it
needs independent use, replacement, verification or composition. Models should expose
their relations, units, assumptions and sources to another consumer.
Draft a component from a spec, checked plans or a receipt using draft-component. Publish the
document as project knowledge. An open decomposition can have requirements but no entry.
For shared reuse only, call admit with preview=true, compare the candidates, then submit
review and decision. Store or read bytes with blob using the complete returned IRI unchanged. Use deliver
for an implementation's declared layout. Distinguish delivery, actual use and adaptation.
Use draft-goal, publish, propose, check-plan and run individually for explicit control or
diagnostics. A partial candidate is a lead. Run only a checked, ready plan.
Use open-project with foundations=true only to register the bundled verification components.
Use distinct name IRIs for repeated concepts. Inspect decisions, activities and claim_results
separately from accepted. On a declared handoff, resume the same execution with the
request, actual respondent and role, basis, conditions and value or unable reason.
Keep conditional outputs and unverified claims distinct from accepted evidence.
Start with reproducible observations if the
overall acceptance criterion is unclear. Label each result with its evidence and scope:
a passing baseline does not establish that the device is stable enough. Record what still
needs a user decision. Never invent a threshold on the user's behalf."""


async def serve(workspace, library):
    server = Server("noema", instructions=INSTRUCTIONS)

    @server.list_tools()
    async def list_tools():
        return [
            types.Tool(name=action, description=ACTIONS[action][0], inputSchema=tool_schema(action))
            for action in ACTIONS
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        result = await asyncio.to_thread(dispatch, workspace, dict(arguments, action=name), library=library)
        return types.CallToolResult(
            structuredContent=result,
            isError="error" in result,
            content=[types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
        )

    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main():
    parser = argparse.ArgumentParser(prog="noema-mcp")
    parser.add_argument("--workspace", type=Path, help="Directory for shared execution and evidence")
    parser.add_argument("--library", type=Path, help="Directory for the component file library")
    args = parser.parse_args()
    workspace = args.workspace or shared_workspace()
    library = args.library
    if library is None:
        library = workspace / "library" if args.workspace is not None else workspace.parent / "library"
    asyncio.run(serve(workspace, library))


if __name__ == "__main__":
    main()
