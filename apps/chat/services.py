"""Orquestación del chat (corre on-premise): retrieval local + LLM en la nube vía abstracción."""
from __future__ import annotations

import time

from django.conf import settings

from apps.llm.agent import run_agent
from apps.llm.base import Message as LLMMessage
from apps.llm.router import STANDARD, get_provider, resolve_model
from apps.mcp.tools import ToolContext, execute, tool_defs

from .models import ChatMessage, Conversation, ToolInvocation
from .prompts import build_system_prompt


def make_retriever(embedder, accessible_causa_ids):
    """Closure de retrieval para producción: pgvector + embedder local.

    Acota SIEMPRE a las causas que el usuario sigue (`accessible_causa_ids`). Si la tool
    pide causas concretas, se intersecan con las accesibles (no se puede consultar una
    causa que no se sigue). Si no pide ninguna → todas las accesibles (cross-causa).
    """
    accessible = set(accessible_causa_ids or [])

    def retriever(*, causa_ids, query, k):
        if causa_ids:
            scope = [c for c in causa_ids if c in accessible]
        else:
            scope = list(accessible)
        if not scope:
            return []
        from apps.rag.retrieval import hybrid_search  # import perezoso (pgvector)
        qvec = embedder.embed([query])[0]
        chunks = hybrid_search(causa_ids=scope, query=query, query_embedding=qvec, k=k)
        return [{"content": c.content, "meta": c.meta, "causa_id": c.causa_id} for c in chunks]
    return retriever


def answer_question(*, conversation, user_input, provider=None, tier=STANDARD,
                    embedder=None, retriever=None, persist=True, tool_names=None,
                    max_iterations=6, bill=True, user_already_persisted=False, progress=None):
    """Responde una pregunta del usuario usando el loop agéntico + tools.

    Devuelve el LLMResponse final. Persiste los mensajes y las invocaciones de tools.
    `user_already_persisted=True` (modo async): el mensaje del usuario ya fue creado por
    el web al encolar el job → no se vuelve a guardar ni a anexar al historial.
    `progress(phase=, percent=, message=)` (opcional): callback para reportar avance en
    lenguaje no técnico (lo usa el worker para alimentar el indicador del chat).
    """
    def _report(phase, percent, message):
        if progress:
            try:
                progress(phase=phase, percent=percent, message=message)
            except Exception:
                pass

    org = conversation.organization
    if provider is None:
        provider = get_provider()
    model = resolve_model(tier, provider.name)
    system = build_system_prompt(conversation)

    history = [
        LLMMessage(role=m.role, content=m.content)
        for m in conversation.messages.filter(role__in=["user", "assistant"])
    ]
    if not user_already_persisted:
        history.append(LLMMessage(role="user", content=user_input))

    # Alcance del usuario: las causas (globales) que SIGUE.
    from apps.causas.models import Causa
    accessible = set(Causa.objects.filter(usuarios=conversation.user).values_list("id", flat=True))

    if retriever is None and embedder is not None:
        retriever = make_retriever(embedder, accessible)
    ctx = ToolContext(
        organization=org, user=conversation.user, embedder=embedder,
        retriever=retriever, default_causa_id=conversation.causa_id,
        accessible_causa_ids=accessible,
    )
    tools = tool_defs(tool_names)

    invocations = []
    _phase_msgs = [
        "Buscando en los documentos de la causa…",
        "Revisando los antecedentes…",
        "Afinando la respuesta…",
    ]
    _step = {"n": 0}

    def executor(name, args):
        i = min(_step["n"], len(_phase_msgs) - 1)
        _report("working", min(45 + _step["n"] * 15, 80), _phase_msgs[i])
        _step["n"] += 1
        t0 = time.time()
        res = execute(name, args, ctx)
        invocations.append((name, args, res, int((time.time() - t0) * 1000)))
        return res

    if bill:
        from apps.billing.services import can_afford
        if not can_afford(org, "chat_answer", 1):
            from apps.llm.base import LLMResponse
            msg = "No tienes crédito suficiente para esta consulta. Recarga para continuar."
            if persist:
                if not user_already_persisted:
                    ChatMessage.objects.create(conversation=conversation, role="user", content=user_input)
                ChatMessage.objects.create(conversation=conversation, role="assistant", content=msg, provider="system")
            return LLMResponse(content=msg, provider="system")

    _report("thinking", 20, "Analizando tu consulta…")
    final, _ = run_agent(
        provider, system=system, messages=history, tools=tools,
        tool_executor=executor, model=model, max_iterations=max_iterations,
        max_tokens=getattr(settings, "CHAT_MAX_TOKENS", 4096),
    )
    # Si el modelo se quedó sin cupo de salida, avisa para que el usuario pueda pedir continuar.
    if final.truncated and final.content:
        final.content += ("\n\n_(La respuesta es extensa y pudo quedar incompleta aquí. "
                          'Escríbeme "continúa" para ver el resto.)_')

    if persist:
        if not user_already_persisted:
            ChatMessage.objects.create(conversation=conversation, role="user", content=user_input)
        am = ChatMessage.objects.create(
            conversation=conversation, role="assistant", content=final.content,
            provider=final.provider or provider.name, model=final.model or model,
            input_tokens=final.usage.input_tokens, output_tokens=final.usage.output_tokens,
        )
        for name, args, res, ms in invocations:
            ToolInvocation.objects.create(
                conversation=conversation, message=am, tool_name=name,
                arguments=args, result=res if isinstance(res, dict) else {"value": res},
                ok=not (isinstance(res, dict) and "error" in res), ms=ms,
            )
    if bill:
        try:
            from apps.billing.services import charge
            from apps.llm.costs import estimate_cost
            cost = estimate_cost(final.model or model, final.usage.input_tokens, final.usage.output_tokens)
            charge(org, "chat_answer", 1, tokens=final.usage.total, ref=f"conv:{conversation.id}",
                   details={"user_id": conversation.user_id}, estimated_cost=cost)
        except Exception:
            pass
    return final
