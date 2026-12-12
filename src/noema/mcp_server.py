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
Resume the matching note; keep unrelated tasks separate. Use the stable project_id and task
identifier to mint distinct goal and execution IRIs. Write requested outputs in the project.

Use discover before authoring. Reuse a matching revision or add an implementation.
For a new component, publish a JSON-LD named graph as knowledge with preview=true, review
the candidates, then submit review and decision (author IRI, choice, reason, boundary,
evidence_limits). Use library_files to locate the revision's files relative to the component
library. Record source materials by their byte digests with blob.
Formalize a goal when it has a checkable deliverable. For publish(kind=goal) submit a named
JSON-LD graph with a named n:Goal and n:requires pointing to the output concept IRI.
Use propose and check-plan, then run
a ready plan, or resume the same execution. Start with reproducible observations if the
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
