"""Proveedor de prueba: devuelve respuestas predefinidas (para tests y dev)."""
from __future__ import annotations

from ..base import LLMResponse, Message, ToolDef
from typing import Optional


class FakeProvider:
    name = "fake"

    def __init__(self, scripted: Optional[list[LLMResponse]] = None):
        # Lista de respuestas a devolver en orden en cada llamada a chat().
        self._scripted = list(scripted or [])
        self.calls: list[dict] = []

    def chat(self, *, system, messages, tools=None, model, max_tokens=1024, temperature=0.5) -> LLMResponse:
        self.calls.append({"system": system, "messages": list(messages), "tools": tools, "model": model})
        if self._scripted:
            return self._scripted.pop(0)
        return LLMResponse(content="(respuesta fake)", model=model, provider="fake")
