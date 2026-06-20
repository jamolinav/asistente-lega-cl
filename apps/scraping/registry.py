"""Registry de scrapers por competencia (no se comparten entre competencias)."""
from __future__ import annotations

from .base import CausaScraper
from .civil import CivilScraper

_SCRAPERS: dict[str, type[CausaScraper]] = {
    CivilScraper.competencia_codigo: CivilScraper,
    # "penal": PenalScraper,  (futuro)
}


def get_scraper(competencia_codigo: str, **kwargs) -> CausaScraper:
    cls = _SCRAPERS.get(competencia_codigo)
    if cls is None:
        raise ValueError(f"No hay scraper para la competencia: {competencia_codigo}")
    return cls(**kwargs)
