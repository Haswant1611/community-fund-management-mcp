"""Official MCP Python SDK stdio server for Community Bridge funding.

Keep this module free of eager ``server`` imports so ``python -m app.mcp.server``
runs without emitting a ``runpy`` RuntimeWarning.
"""

__all__ = ["server", "tools"]
