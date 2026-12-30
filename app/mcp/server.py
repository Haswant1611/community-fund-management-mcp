"""Stdio MCP server entrypoint using third-party ``fastmcp`` (``FastMCP``).

Usage:
    STAFF_ID=case_worker_1 python -m app.mcp.server

All application logs are directed strictly to stderr and ``show_banner=False``
ensures stdout remains reserved exclusively for MCP JSON-RPC protocol frames.
"""

from __future__ import annotations

from fastmcp import FastMCP
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.tools import ToolResult
from mcp import types

from app import __version__
from app.config import configure_logging
from app.mcp.tools import _build_error_result, register_tools, validate_tool_arguments

logger = configure_logging()


class ToolGuardAndErrorMiddleware(Middleware):
    """Reject unknown tools / extra arguments and normalize all tool errors centrally."""

    async def on_call_tool(
        self,
        context: MiddlewareContext[types.CallToolRequestParams],
        call_next: CallNext[types.CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        tool_name = context.message.name
        tool_arguments = context.message.arguments or {}
        try:
            validate_tool_arguments(tool_name, tool_arguments)
            return await call_next(context)
        except Exception as raised_error:
            return _build_error_result(
                raised_error,
                source_context=f"mcp:{tool_name}",
            )


def build_mcp_server() -> FastMCP:
    """Create and configure the Community Bridge FastMCP server with all 12 tools."""
    mcp_server = FastMCP(
        name="community-bridge-funding",
        version=__version__,
        instructions=(
            "Headless MCP server for nonprofit emergency assistance funding. "
            "Caller identity, role, and nonprofit scope are resolved server-side from STAFF_ID."
        ),
        middleware=[ToolGuardAndErrorMiddleware()],
        strict_input_validation=True,
        mask_error_details=True,
    )
    register_tools(mcp_server)
    return mcp_server


def main() -> None:
    mcp_server = build_mcp_server()
    logger.info("starting_fastmcp_stdio_server version=%s", __version__)
    mcp_server.run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
