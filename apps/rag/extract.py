"""Extracción de texto de PDF con OCR para escaneados.

Estrategia: PyMuPDF (capa de texto nativa, rápida y precisa) y, si una página viene
escaneada (sin texto), OCR con Tesseract. Degrada con elegancia: si falta PyMuPDF usa
pypdf; si falta Tesseract, devuelve lo que haya. PJUD usa cifrado de permisos (sin clave).
"""
from __future__ import annotations

import logging

from django.conf import settings

logger = logging.getLogger("rag")


def _cfg(name, default):
    return getattr(settings, name, default)


def ocr_image(pil_img, lang=None) -> str:
    """OCR de una imagen PIL. Intenta el idioma configurado y cae a eng/por defecto."""
    try:
        import pytesseract
    except Exception:
        return ""
    lang = lang or _cfg("OCR_LANG", "spa")
    for lng in (lang, "eng", None):
        try:
            return (pytesseract.image_to_string(pil_img, lang=lng) if lng
                    else pytesseract.image_to_string(pil_img)) or ""
        except Exception:
            continue
    return ""


def _ocr_page(page) -> str:
    try:
        from PIL import Image
        pix = page.get_pixmap(dpi=int(_cfg("OCR_DPI", 200)), annots=False)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        return ocr_image(img)
    except Exception as exc:  # noqa: BLE001
        logger.warning("OCR de página falló: %s", exc)
        return ""


def _extract_fitz(path: str) -> str:
    import fitz  # PyMuPDF

    try:
        fitz.TOOLS.mupdf_display_errors(False)  # calla errores ruidosos de anotaciones
    except Exception:
        pass
    ocr_enabled = bool(_cfg("OCR_ENABLED", True))
    parts, ocr_pages = [], 0
    ocr_cap = int(_cfg("OCR_MAX_PAGES", 40))  # tope de páginas a OCRear por documento
    with fitz.open(path) as doc:
        for page in doc:
            t = page.get_text("text") or ""
            if ocr_enabled and len(t.strip()) < 25 and ocr_pages < ocr_cap:
                ocr_text = _ocr_page(page)
                if len(ocr_text.strip()) > len(t.strip()):
                    t = ocr_text
                    ocr_pages += 1
            parts.append(t)
    if ocr_pages:
        logger.info("[extract] %s: OCR aplicado a %d página(s)", path, ocr_pages)
    return "\n\n".join(parts).strip()


def _extract_pypdf(path: str) -> str:
    from pypdf import PdfReader

    try:
        reader = PdfReader(path)
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                logger.warning("PDF cifrado no legible: %s", path)
                return ""
        pages = []
        for page in reader.pages:
            try:
                pages.append(page.extract_text() or "")
            except Exception:
                pages.append("")
        return "\n\n".join(pages).strip()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Error leyendo PDF %s: %s", path, exc)
        return ""


def extract_pdf_text(path: str) -> str:
    try:
        return _extract_fitz(path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[extract] PyMuPDF no disponible/falló (%s); uso pypdf.", exc)
        return _extract_pypdf(path)
