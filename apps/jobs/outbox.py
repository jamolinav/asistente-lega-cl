"""Outbox local on-premise: si la nube no responde al subir un resultado, se guarda
aquí y un reintento lo sube después (durabilidad ante cortes de red)."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

DEFAULT_PATH = os.getenv("WORKER_OUTBOX_PATH", str(Path(tempfile.gettempdir()) / "asistente_legal_outbox.jsonl"))


def save(job_id: int, payload: dict, path: str = DEFAULT_PATH) -> None:
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"job_id": job_id, "payload": payload}, ensure_ascii=False) + "\n")


def drain(path: str = DEFAULT_PATH):
    """Devuelve y vacía las entradas pendientes (el caller las reintenta)."""
    p = Path(path)
    if not p.exists():
        return []
    lines = [ln for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]
    p.unlink(missing_ok=True)
    return [json.loads(ln) for ln in lines]
