"""MCP access to the same explicit process operations as the CLI."""

from mcp.server.fastmcp import FastMCP

from . import api


mcp = FastMCP("Noema")


@mcp.tool()
def open_project(project_root: str, enabled: bool | None = None,
                 libraries: list[str] | None = None, workspace: str | None = None) -> dict:
    """Read project work and explicitly configure discovery and component libraries."""
    return api.open_project(project_root, enabled=enabled, libraries=libraries, workspace=workspace)


@mcp.tool()
def discover(project_root: str, query: str | None = None, concept: str | None = None,
             relation: str | None = None, libraries: list[str] | None = None,
             offset: int = 0, limit: int = 20) -> dict:
    """Find component descriptions and applicability limits for an external selection."""
    return api.discover(project_root, query=query, concept=concept, relation=relation,
                        libraries=libraries, offset=offset, limit=limit)


@mcp.tool()
def advance(project_root: str, request: str, action: str = "start", component: str | dict | None = None,
            definition: dict | None = None, inputs: dict | None = None, sources: dict | None = None,
            run: str | None = None, base: str | None = None, change: dict | None = None,
            answers: list[dict] | None = None, limits: dict | None = None, mode: str = "run",
            libraries: list[str] | None = None, simulation: bool = False, detail: bool = False) -> dict:
    """Start an explicit process, answer its questions, or revise it using checked earlier work."""
    return api.advance(project_root, request=request, action=action, component=component,
        definition=definition, inputs=inputs, sources=sources, run=run, base=base, change=change,
        answers=answers, limits=limits, mode=mode, libraries=libraries, simulation=simulation, detail=detail)


@mcp.tool()
def inspect(project_root: str, run: str | None = None, component: str | dict | None = None,
            libraries: list[str] | None = None, current: bool = False,
            pointer: str | None = None, offset: int = 0, limit: int | None = None,
            operation: str | None = None) -> dict:
    """Inspect a run, selected records or the current contract of a specialist operation."""
    return api.inspect(project_root, run=run, component=component, libraries=libraries,
                       current=current, pointer=pointer,
                       offset=offset, limit=limit, operation=operation)


@mcp.tool()
def operate(project_root: str, operation: str, arguments: dict) -> dict:
    """Define, qualify, publish, extract, deliver or transfer explicitly selected knowledge."""
    return api.operate(project_root, operation=operation, arguments=arguments)


def main():
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
