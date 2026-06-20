"""Adaptador OpenAI (Chat Completions). Las funciones de conversión son puras
(sin SDK) para poder testearlas sin red ni dependencias."""
from __future__ import annotations

import json
from typing import Optional

from ..base import LLMProvider, LLMResponse, LLMUsage, Message, ToolCall, ToolDef


def to_openai_messages(system: str, messages: list[Message]) -> list[dict]:
    out: list[dict] = []
    if system:
        out.append({"role": "system", "content": system})
    for m in messages:
        if m.role == "assistant" and m.tool_calls:
            out.append({
                "role": "assistant",
                "content": m.content or None,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)},
                    }
                    for tc in m.tool_calls
                ],
            })
        elif m.role == "tool":
            out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content})
        else:
            out.append({"role": m.role, "content": m.content})
    return out


def to_openai_tools(tools: Optional[list[ToolDef]]) -> Optional[list[dict]]:
    if not tools:
        return None
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
        for t in tools
    ]


def parse_openai_response(resp) -> LLMResponse:
    msg = resp.choices[0].message
    tool_calls = []
    for tc in (getattr(msg, "tool_calls", None) or []):
        try:
            args = json.loads(tc.function.arguments or "{}")
        except (json.JSONDecodeError, TypeError):
            args = {}
        tool_calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
    usage = getattr(resp, "usage", None)
    return LLMResponse(
        content=getattr(msg, "content", None) or "",
        tool_calls=tool_calls,
        usage=LLMUsage(getattr(usage, "prompt_tokens", 0) or 0, getattr(usage, "completion_tokens", 0) or 0),
        model=getattr(resp, "model", ""),
        provider="openai",
        truncated=(getattr(resp.choices[0], "finish_reason", None) == "length"),
        raw=resp,
    )


class OpenAIProvider:
    name = "openai"

    def __init__(self, client=None):
        self._client = client

    def _get_client(self):
        if self._client is None:
            from openai import OpenAI  # import perezoso
            self._client = OpenAI()
        return self._client

    def chat(self, *, system, messages, tools=None, model, max_tokens=1024, temperature=0.5) -> LLMResponse:
        kwargs = {
            "model": model,
            "messages": to_openai_messages(system, messages),
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        oa_tools = to_openai_tools(tools)
        if oa_tools:
            kwargs["tools"] = oa_tools
        resp = self._get_client().chat.completions.create(**kwargs)
        return parse_openai_response(resp)


assert isinstance(OpenAIProvider(), LLMProvider)
