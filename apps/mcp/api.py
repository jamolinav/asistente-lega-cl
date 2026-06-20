"""Endpoint MCP sobre HTTP (JSON-RPC). Auth por bearer token de organización.

Implementa initialize / tools/list / tools/call. Las tools de dominio (metadata)
se ejecutan directo; las de RAG (on-premise) se puentearán vía Jobs en producción.
"""
from __future__ import annotations

import json

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import server
from .models import McpApiToken
from .tools import ToolContext

PROTOCOL_VERSION = "2024-11-05"


def _resolve_token(request):
    auth = request.headers.get("Authorization", "")
    token = auth[7:] if auth.startswith("Bearer ") else ""
    if not token:
        return None
    return McpApiToken.objects.filter(token=token, is_active=True).select_related("organization").first()


def _rpc(id_, result=None, error=None):
    body = {"jsonrpc": "2.0", "id": id_}
    if error is not None:
        body["error"] = error
    else:
        body["result"] = result
    return JsonResponse(body)


@csrf_exempt
@require_POST
def mcp_endpoint(request):
    apitoken = _resolve_token(request)
    if apitoken is None:
        return JsonResponse({"error": "unauthorized"}, status=401)

    try:
        body = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return _rpc(None, error={"code": -32700, "message": "parse error"})

    method = body.get("method")
    params = body.get("params") or {}
    rpc_id = body.get("id")

    if method == "initialize":
        return _rpc(rpc_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "asistente-legal-cl", "version": "1.0"},
        })

    if method == "tools/list":
        return _rpc(rpc_id, {"tools": server.list_tools()})

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        from apps.causas.models import Causa
        if apitoken.created_by_id:
            accessible = set(Causa.objects.filter(usuarios=apitoken.created_by).values_list("id", flat=True))
        else:  # token sin usuario → causas creadas por la organización del token
            accessible = set(Causa.objects.filter(organization=apitoken.organization).values_list("id", flat=True))
        ctx = ToolContext(organization=apitoken.organization, user=apitoken.created_by,
                          accessible_causa_ids=accessible)
        out = server.call_tool(name, arguments, ctx)
        is_error = isinstance(out, dict) and "error" in out
        return _rpc(rpc_id, {
            "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, default=str)}],
            "isError": is_error,
        })

    return _rpc(rpc_id, error={"code": -32601, "message": f"método no soportado: {method}"})
