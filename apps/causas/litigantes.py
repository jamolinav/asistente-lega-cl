"""Identificación automática del ROL del usuario en una causa (¿es litigante? ¿demandante o
demandado?), cruzando su RUT (vía principal) o su nombre completo (respaldo) con los
`Litigante` de la causa. Sirve para personalizar las respuestas/recomendaciones de la IA.

Todo es best-effort y OPCIONAL: si el usuario no dio RUT ni un nombre que calce, devuelve None.
"""
from __future__ import annotations

import re
import unicodedata

_STOP = {"de", "del", "la", "las", "los", "san", "y", "e"}


def norm_rut(s: str) -> str:
    """Normaliza un RUT para comparar sin importar puntos/guion/espacios. '12.345.678-9' → '123456789'."""
    out = "".join(ch for ch in str(s or "") if ch.isalnum())
    return out.upper()  # K mayúscula


def _name_tokens(s: str) -> set:
    s = unicodedata.normalize("NFKD", str(s or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return {t for t in re.findall(r"[a-z]+", s) if len(t) >= 3 and t not in _STOP}


def identificar_rol(user, causa):
    """Devuelve {litigante, rol, nombre, via, confianza} si el usuario calza con un litigante, o None.

    via='rut' (confianza alta) o 'nombre' (media). El match por nombre exige que TODOS los
    tokens del nombre del usuario estén en el nombre del litigante (evita falsos positivos por
    un solo apellido común), con al menos 2 tokens.
    """
    litigantes = list(causa.litigantes.all())
    if not litigantes:
        return None

    urut = norm_rut(getattr(user, "rut", ""))
    if urut:
        for li in litigantes:
            if li.rut and norm_rut(li.rut) == urut:
                return {"litigante": li, "rol": li.participante or "parte",
                        "nombre": li.nombre_razon_social, "via": "rut", "confianza": "alta"}

    utok = _name_tokens(getattr(user, "full_name", ""))
    if len(utok) >= 2:
        for li in litigantes:
            ltok = _name_tokens(li.nombre_razon_social)
            if ltok and utok <= ltok:
                return {"litigante": li, "rol": li.participante or "parte",
                        "nombre": li.nombre_razon_social, "via": "nombre", "confianza": "media"}
    return None
