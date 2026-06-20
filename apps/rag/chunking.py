"""Chunking consciente de estructura legal (español).

Segmenta por marcadores legales y párrafos, luego empaqueta en chunks con
solape. Mejora el corte fijo por caracteres de la v1, que partía
resoluciones/considerandos a media frase.
"""
from __future__ import annotations

import re

# Marcadores de sección legal: conviene empezar un segmento en ellos.
_HEADING_RE = re.compile(
    r"(?im)^\s*("
    r"VISTOS|VISTO|CONSIDERANDO|TENIENDO PRESENTE|Y TENIENDO PRESENTE|"
    r"RESUELVO|SE RESUELVE|RESUELVE|POR TANTO|POR ESTAS CONSIDERACIONES|"
    r"DECLARO|DECLARA|NOTIF[IÍ]QUESE|REG[IÍ]STRESE|ARCH[IÍ]VESE|"
    r"PRIMERO|SEGUNDO|TERCERO|CUARTO|QUINTO|SEXTO|S[EÉ]PTIMO|OCTAVO|NOVENO|D[EÉ]CIMO|"
    r"ART[IÍ]CULO|ARTICULO"
    r")\b"
)


def _normalize(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _segments(text: str) -> list[str]:
    """Divide en segmentos por párrafos y marcadores legales internos."""
    segs: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        p = paragraph.strip()
        if not p:
            continue
        idxs = [m.start() for m in _HEADING_RE.finditer(p)]
        if len(idxs) <= 1:
            segs.append(p)
            continue
        prev = 0
        for i in idxs:
            if i > prev:
                seg = p[prev:i].strip()
                if seg:
                    segs.append(seg)
                prev = i
        tail = p[prev:].strip()
        if tail:
            segs.append(tail)
    return segs


def chunk_legal_text(text: str, *, max_chars: int = 1200, overlap: int = 150) -> list[str]:
    """Devuelve una lista de chunks respetando la estructura legal cuando es posible."""
    text = _normalize(text)
    if not text:
        return []
    chunks: list[str] = []
    buf = ""
    for seg in _segments(text):
        if not buf:
            buf = seg
        elif len(buf) + 1 + len(seg) <= max_chars:
            buf = f"{buf}\n{seg}"
        else:
            chunks.append(buf)
            tail = buf[-overlap:] if overlap and len(buf) > overlap else ""
            buf = f"{tail}\n{seg}".strip() if tail else seg
        # Segmento gigante: partir duro para no exceder demasiado.
        while len(buf) > int(max_chars * 1.5):
            chunks.append(buf[:max_chars])
            buf = buf[max_chars - overlap:]
    if buf.strip():
        chunks.append(buf.strip())
    return [c.strip() for c in chunks if c.strip()]
