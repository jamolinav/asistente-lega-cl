"""Tipos comunes de la capa LLM (proveedor-agnósticos)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Protocol, runtime_checkable


@dataclass
class ToolDef:
    name: str
    description: str
    parameters: dict  # JSON Schema


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class Message:
    role: str                       # system | user | assistant | tool
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)   # assistant
    tool_call_id: Optional[str] = None                          # tool result
    name: Optional[str] = None                                  # nombre de la tool


@dataclass
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass
class LLMResponse:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: LLMUsage = field(default_factory=LLMUsage)
    model: str = ""
    provider: str = ""
    truncated: bool = False  # el modelo se quedó sin cupo de salida (max_tokens / length)
    raw: Any = None

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


@runtime_checkable
class LLMProvider(Protocol):
    name: str

    def chat(
        self,
        *,
        system: str,
        messages: list[Message],
        tools: Optional[list[ToolDef]] = None,
        model: str,
        max_tokens: int = 1024,
        temperature: float = 0.5,
    ) -> LLMResponse: ...
