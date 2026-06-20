"""Detección de FECHAS RELEVANTES (audiencias, comparendos, remates…) en los PDF.

Para cada fecha que aparece cerca de una palabra clave (p. ej. "audiencia"), guarda la
fecha + su contexto y RECORTA una imagen de la línea exacta del documento (la "foto" del
dato) para mostrársela al usuario en el chat. Funciona en PDF con texto nativo (coordenadas
de PyMuPDF) y en PDF escaneados (coordenadas del OCR de Tesseract).
"""
from __future__ import annotations

import logging
import os
import re

from django.conf import settings

logger = logging.getLogger("rag")

_MESES = {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
          "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
          "noviembre": 11, "diciembre": 12}

_DATE_NUM = re.compile(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\b")
_DATE_TXT = re.compile(r"\b(\d{1,2})\s+de\s+(" + "|".join(_MESES) + r")\s+(?:de\s+)?(\d{4})\b", re.I)

_DEFAULT_KEYWORDS = ["audiencia", "comparendo", "vista de la causa", "vista de causa",
                     "juicio oral", "alegato", "remate", "subasta", "fija audiencia",
                     "fija dia", "fija día", "citaci", "cita a las"]


def _cfg(name, default):
    return getattr(settings, name, default)


def _silence_mupdf():
    """Calla los errores ruidosos de MuPDF (anotaciones sin appearance stream, etc.)."""
    try:
        import fitz
        fitz.TOOLS.mupdf_display_errors(False)
    except Exception:
        pass


def _keywords():
    return [k.lower() for k in _cfg("AUDIENCIA_KEYWORDS", _DEFAULT_KEYWORDS)]


def _to_iso(parts, textual=False):
    try:
        if textual:
            d, mes, y = int(parts[0]), _MESES[parts[1].lower()], int(parts[2])
        else:
            d, m, y = int(parts[0]), int(parts[1]), int(parts[2])
            if y < 100:
                y += 2000
            mes = m
        from datetime import date
        return date(y, mes, d).isoformat()
    except Exception:
        return None


def _iter_dates(text):
    for m in _DATE_NUM.finditer(text):
        yield m.start(), m.end(), m.group(0), _to_iso(m.groups(), textual=False)
    for m in _DATE_TXT.finditer(text):
        yield m.start(), m.end(), m.group(0), _to_iso(m.groups(), textual=True)


def _ocr_data(img):
    """image_to_data con fallback de idioma. Devuelve el dict de pytesseract o None."""
    import pytesseract
    lang = _cfg("OCR_LANG", "spa")
    for lng in (lang, "eng", None):
        try:
            kw = {"output_type": pytesseract.Output.DICT}
            if lng:
                kw["lang"] = lng
            return pytesseract.image_to_data(img, **kw)
        except Exception:
            continue
    return None


def _page_words(page):
    """[{text,x0,y0,x1,y1}] + modo ('native'|'ocr') + imagen PIL (si OCR, para recortar)."""
    native = page.get_text("words")  # (x0,y0,x1,y1,word,block,line,wno)
    if len(native) >= 8:
        words = [{"text": w[4], "x0": w[0], "y0": w[1], "x1": w[2], "y1": w[3]}
                 for w in native if (w[4] or "").strip()]
        return words, "native", None
    # escaneado → OCR con cajas
    try:
        from PIL import Image
        pix = page.get_pixmap(dpi=int(_cfg("OCR_DPI", 200)), annots=False)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        data = _ocr_data(img)
        if not data:
            return [], "none", None
        words = []
        for i, txt in enumerate(data["text"]):
            if txt and txt.strip():
                x, y, w, h = data["left"][i], data["top"][i], data["width"][i], data["height"][i]
                words.append({"text": txt, "x0": x, "y0": y, "x1": x + w, "y1": y + h})
        return words, "ocr", img
    except Exception as exc:  # noqa: BLE001
        logger.warning("[insights] OCR words falló: %s", exc)
        return [], "none", None


def _group_lines(words):
    """Agrupa palabras en líneas por su coordenada vertical."""
    lines = []
    for w in sorted(words, key=lambda w: ((w["y0"] + w["y1"]) / 2, w["x0"])):
        cy = (w["y0"] + w["y1"]) / 2
        h = max(1.0, w["y1"] - w["y0"])
        for ln in lines:
            if abs(ln["cy"] - cy) <= max(4.0, h * 0.7):
                ln["words"].append(w)
                break
        else:
            lines.append({"cy": cy, "words": [w]})
    for ln in lines:
        ln["words"].sort(key=lambda w: w["x0"])
        ln["text"] = " ".join(w["text"] for w in ln["words"])
        ln["has_date"] = any(True for _ in _iter_dates(ln["text"]))
    return sorted(lines, key=lambda ln: ln["cy"])


def _bbox_of(ws):
    return (min(w["x0"] for w in ws), min(w["y0"] for w in ws),
            max(w["x1"] for w in ws), max(w["y1"] for w in ws))


def _crop(page, img, mode, bbox, out_path, pad=6):
    x0, y0, x1, y1 = bbox
    try:
        if mode == "native":
            import fitz
            rect = fitz.Rect(x0 - pad, y0 - pad, x1 + pad, y1 + pad)
            zoom = int(_cfg("SNIPPET_DPI", 200)) / 72.0
            page.get_pixmap(clip=rect, matrix=fitz.Matrix(zoom, zoom), annots=False).save(out_path)
        else:
            W, H = img.size
            crop = img.crop((max(0, int(x0 - pad)), max(0, int(y0 - pad)),
                             min(W, int(x1 + pad)), min(H, int(y1 + pad))))
            crop.save(out_path)
        return out_path
    except Exception as exc:  # noqa: BLE001
        logger.warning("[insights] recorte falló: %s", exc)
        return ""


def detect_fechas(pdf_path: str, out_dir: str, *, max_pages: int = 40, ctx: int = 140) -> list:
    """Devuelve [{tipo, fecha_texto, fecha_iso, contexto, page, snippet_path, ocr}]."""
    try:
        import fitz  # noqa: F401
    except Exception:
        return []
    _silence_mupdf()
    os.makedirs(out_dir, exist_ok=True)
    keywords = _keywords()
    findings, seen = [], set()
    try:
        doc = fitz.open(pdf_path)
    except Exception:
        return []
    try:
        for pno, page in enumerate(doc):
            if pno >= max_pages:
                break
            words, mode, img = _page_words(page)
            if not words:
                continue
            lines = _group_lines(words)
            for i, ln in enumerate(lines):
                text, spans = "", []
                for w in ln["words"]:
                    s = len(text)
                    text += w["text"] + " "
                    spans.append((s, s + len(w["text"]), w))
                low = text.lower()
                prev = lines[i - 1] if i > 0 else None
                for ms, me, fecha_texto, fecha_iso in _iter_dates(text):
                    # keyword en la MISMA línea, o en la anterior si esa no trae su propia fecha
                    tipo = next((k for k in keywords if k in low), None)
                    used_prev = False
                    if not tipo and prev is not None and not prev["has_date"]:
                        tipo = next((k for k in keywords if k in prev["text"].lower()), None)
                        used_prev = bool(tipo)
                    if not tipo:
                        continue
                    key = (fecha_iso or fecha_texto.lower(), tipo)
                    if key in seen:
                        continue
                    seen.add(key)
                    idx = len(findings) + 1
                    stem = "".join(ch for ch in os.path.basename(pdf_path) if ch.isalnum())[:20]
                    snippet = _crop(page, img, mode, _bbox_of(ln["words"]),
                                    os.path.join(out_dir, f"fecha_{stem}_{idx}.png"))
                    contexto = ((prev["text"] + " ") if used_prev else "") + text
                    findings.append({
                        "tipo": tipo, "fecha_texto": fecha_texto, "fecha_iso": fecha_iso,
                        "contexto": " ".join(contexto.split())[:300],
                        "page": pno, "snippet_path": snippet, "ocr": mode == "ocr",
                    })
    finally:
        doc.close()
    return findings
