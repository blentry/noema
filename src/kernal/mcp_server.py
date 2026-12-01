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


async def serve(workspace):
    server = Server("kernal")

    @server.list_tools()
    async def list_tools():
        return [
            types.Tool(
                name=action, description=DESCRIPTIONS[action], inputSchema=tool_schema(action)
            )
            for action in ACTIONS
        ]

    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        result = await asyncio.to_thread(
            dispatch, workspace, dict(arguments, action=name), Path.cwd()
        )
        return types.CallToolResult(
            structuredContent=result,
            isError="error" in result,
            content=[types.TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
        )

    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


DESCRIPTIONS = {
    "plan": "Plan a project or a component use, validate definitions, revise a goal or freeze a component plan.",
    "resume": "Continue a project or component execution after supplying a step, independent evidence or additional budget.",
    "discover": "Use describe with an empty payload to browse categories. Search Components by query or output_type, or use terms to resolve vocabulary identifiers in a fixed language and snapshot.",
    "run": "Run an engineering project from its directory, or execute a frozen component call.",
    "submit": "Import a local file with a typed output port and its vocabulary context, or deliver material to a waiting step.",
    "inspect": "Inspect a report, gap, execution status, trace, verdict, qualification, impact, usage or artifact.",
    "register": "Publish a Component, qualify or publish a vocabulary/engineering Package, or record a lifecycle event or a scoped counterexample disposition.",
}


def main():
    parser = argparse.ArgumentParser(prog="kernal-mcp")
    parser.add_argument("--workspace", type=Path, default=Path(".kernal"))
    asyncio.run(serve(parser.parse_args().workspace))


if __name__ == "__main__":
    main()
