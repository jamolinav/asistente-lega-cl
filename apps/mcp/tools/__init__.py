"""Capa de tools. Importar registra las tools en el registry."""
from .base import ToolContext, execute, tool_defs, all_tools, get_tool  # noqa: F401
from . import causa_tools  # noqa: F401  (efecto: registra las tools)

__all__ = ["ToolContext", "execute", "tool_defs", "all_tools", "get_tool"]
