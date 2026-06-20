"""Loop agéntico proveedor-agnóstico: alterna llamadas al LLM y ejecución de tools."""
from __future__ import annotations

import json
from typing import Callable, Optional

from .base import LLMProvider, LLMResponse, Message, ToolDef


def run_agent(
    provider: LLMProvider,
    *,
    system: str,
    messages: list[Message],
    tools: Optional[list[ToolDef]],
    tool_executor: Callable[[str, dict], object],
    model: str,
    max_iterations: int = 6,
    max_tokens: int = 1024,
    temperature: float = 0.5,
) -> tuple[LLMResponse, list[Message]]:
    """Ejecuta el ciclo: LLM → (si pide tools) ejecutar → reinyectar → repetir.

    Devuelve (respuesta_final, historial_de_mensajes).
    """
    convo = list(messages)
    last: Optional[LLMResponse] = None
    for _ in range(max_iterations):
        resp = provider.chat(
            system=system, messages=convo, tools=tools,
            model=model, max_tokens=max_tokens, temperature=temperature,
        )
        last = resp
        if not resp.wants_tools:
            return resp, convo
        convo.append(Message(role="assistant", content=resp.content, tool_calls=resp.tool_calls))
        for tc in resp.tool_calls:
            result = tool_executor(tc.name, tc.arguments)
            content = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
            convo.append(Message(role="tool", tool_call_id=tc.id, name=tc.name, content=content))
    return last, convo
