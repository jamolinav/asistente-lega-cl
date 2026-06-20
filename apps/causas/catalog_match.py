"""Mapeo de corte/tribunal de TEXTO LIBRE (extraído por IA en la importación) al CATÁLOGO
OFICIAL de PJUD (cargado por seed_catalog).

Clave del diseño: el nombre del TRIBUNAL suele venir bien ("14º Juzgado Civil de Santiago");
de él se DEDUCE la corte correcta (relación tribunal→corte del catálogo). Así, aunque la IA
no haya extraído la corte (quedaba "—" y rompía el scraping), se recupera sola.

Los tribunales OFICIALES son los que cuelgan de una Corte de Apelaciones ("C.A. de ..."); los
creados por el import (texto libre) cuelgan de cortes "—" u otras no oficiales.
"""
from __future__ import annotations

import re
import unicodedata


def _norm(s: str) -> str:
    """Normaliza para comparar: sin acentos, sin ordinales (º/°/ª), minúsculas, solo alfanum."""
    s = str(s or "")
    for ch in ("º", "ª", "°"):
        s = s.replace(ch, "")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _official_tribunals(comp):
    from apps.catalog.models import Tribunal
    # Oficiales = los que cuelgan de una Corte de Apelaciones ("C.A. de ...").
    return list(Tribunal.objects.filter(competencia=comp, corte__nombre__startswith="C.A.")
                .select_related("corte"))


def find_official_tribunal(comp, name: str):
    """Devuelve el Tribunal OFICIAL que mejor calza con `name` (o None). Trae su corte."""
    n = _norm(name)
    if not n:
        return None
    cands = _official_tribunals(comp)
    for t in cands:                                  # 1) match exacto normalizado
        if _norm(t.nombre) == n:
            return t
    best = None
    for t in cands:                                  # 2) contención (más largo = más específico)
        tn = _norm(t.nombre)
        if tn and (tn in n or n in tn):
            if best is None or len(_norm(best.nombre)) < len(tn):
                best = t
    return best


def find_official_corte(comp, name: str):
    """Devuelve la Corte OFICIAL ('C.A. de ...') que calza con `name` (o None)."""
    from apps.catalog.models import Corte
    n = _norm(name)
    if not n:
        return None
    for c in Corte.objects.filter(competencia=comp, nombre__startswith="C.A."):
        cn = _norm(c.nombre)
        if cn == n or cn in n or n in cn:
            return c
    return None
