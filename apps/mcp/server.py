"""Lógica del servidor MCP: catálogo de tools y ejecución (reusa el registry)."""
from __future__ import annotations

from .tools import ToolContext, all_tools, execute


def list_tools() -> list[dict]:
    """Catálogo en formato MCP (name, description, inputSchema)."""
    return [{"name": t.name, "description": t.description, "inputSchema": t.parameters} for t in all_tools()]


def call_tool(name: str, arguments: dict, ctx: ToolContext) -> dict:
    return execute(name, arguments or {}, ctx)
