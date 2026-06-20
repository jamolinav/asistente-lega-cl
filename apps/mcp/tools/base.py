"""Registry de tools compartido por el orquestador de chat y (en M7) el servidor MCP."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional

from apps.llm.base import ToolDef


@dataclass
class ToolContext:
    """Contexto de ejecución de una tool.

    El acceso a causas es por SEGUIMIENTO: `accessible_causa_ids` es el conjunto de
    causas (globales) que el usuario sigue y puede consultar. `organization` se
    mantiene para billing/identidad, no para acotar causas.
    """

    organization: object
    user: object = None
    embedder: object = None
    retriever: Optional[Callable] = None      # (causa_ids, query, k) -> list[dict(content, meta, causa_id)]
    default_causa_id: object = None
    accessible_causa_ids: Optional[set] = None  # causas que el usuario sigue (None → calcula por usuarios=user)


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: Callable                              # (args: dict, ctx: ToolContext) -> dict

    def as_tooldef(self) -> ToolDef:
        return ToolDef(self.name, self.description, self.parameters)


_REGISTRY: dict[str, Tool] = {}


def register(name: str, description: str, parameters: dict):
    """Decorador para registrar una tool."""
    def deco(fn: Callable) -> Callable:
        _REGISTRY[name] = Tool(name=name, description=description, parameters=parameters, fn=fn)
        return fn
    return deco


def get_tool(name: str) -> Optional[Tool]:
    return _REGISTRY.get(name)


def all_tools() -> list[Tool]:
    return list(_REGISTRY.values())


def tool_defs(names: Optional[list[str]] = None) -> list[ToolDef]:
    return [t.as_tooldef() for t in all_tools() if names is None or t.name in names]


def execute(name: str, args: dict, ctx: ToolContext) -> dict:
    tool = get_tool(name)
    if tool is None:
        return {"error": f"tool desconocida: {name}"}
    try:
        return tool.fn(args or {}, ctx)
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
