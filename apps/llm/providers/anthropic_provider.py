"""Adaptador Anthropic (Messages API). Conversión pura, testeable sin SDK."""
from __future__ import annotations

from typing import Optional

from ..base import LLMProvider, LLMResponse, LLMUsage, Message, ToolCall, ToolDef


def to_anthropic_messages(messages: list[Message]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        if m.role == "assistant" and m.tool_calls:
            blocks = []
            if m.content:
                blocks.append({"type": "text", "text": m.content})
            for tc in m.tool_calls:
                blocks.append({"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.arguments})
            out.append({"role": "assistant", "content": blocks})
        elif m.role == "tool":
            out.append({
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}],
            })
        elif m.role == "assistant":
            out.append({"role": "assistant", "content": m.content})
        else:
            out.append({"role": "user", "content": m.content})
    return out


def to_anthropic_tools(tools: Optional[list[ToolDef]]) -> Optional[list[dict]]:
    if not tools:
        return None
    return [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools]


def parse_anthropic_response(resp) -> LLMResponse:
    text = ""
    tool_calls = []
    for block in getattr(resp, "content", []) or []:
        btype = getattr(block, "type", None)
        if btype == "text":
            text += getattr(block, "text", "") or ""
        elif btype == "tool_use":
            tool_calls.append(ToolCall(id=block.id, name=block.name, arguments=getattr(block, "input", {}) or {}))
    usage = getattr(resp, "usage", None)
    return LLMResponse(
        content=text,
        tool_calls=tool_calls,
        usage=LLMUsage(getattr(usage, "input_tokens", 0) or 0, getattr(usage, "output_tokens", 0) or 0),
        model=getattr(resp, "model", ""),
        provider="anthropic",
        truncated=(getattr(resp, "stop_reason", None) == "max_tokens"),
        raw=resp,
    )


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, client=None):
        self._client = client

    def _get_client(self):
        if self._client is None:
            from anthropic import Anthropic  # import perezoso
            self._client = Anthropic()
        return self._client

    def chat(self, *, system, messages, tools=None, model, max_tokens=1024, temperature=0.5) -> LLMResponse:
        kwargs = {
            "model": model,
            "system": system or "",
            "messages": to_anthropic_messages(messages),
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        an_tools = to_anthropic_tools(tools)
        if an_tools:
            kwargs["tools"] = an_tools
        resp = self._get_client().messages.create(**kwargs)
        return parse_anthropic_response(resp)


assert isinstance(AnthropicProvider(), LLMProvider)
