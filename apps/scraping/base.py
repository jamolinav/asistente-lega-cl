"""Interfaz de scraping POR competencia.

PJUD procesa cada competencia de forma distinta (combobox, layout), por eso cada
competencia tiene su propio scraper. Todos devuelven un ScrapeResult homogéneo.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class ScrapeResult:
    found: bool = False
    header: dict = field(default_factory=dict)          # caratulado, est_adm, etapa, fecha_ingreso…
    litigantes: list = field(default_factory=list)      # [{participante, rut, persona, nombre_razon_social}]
    cuadernos: list = field(default_factory=list)       # [{nombre, pjud_value}]
    historia: list = field(default_factory=list)        # [{cuaderno, folio, tramite, desc_tramite, fec_tramite, foja, docs}]
    notificaciones: list = field(default_factory=list)
    escritos: list = field(default_factory=list)        # escritos por resolver
    exhortos: list = field(default_factory=list)
    anexos: list = field(default_factory=list)
    receptor: list = field(default_factory=list)        # información de receptor
    pdf_files: list = field(default_factory=list)       # [{path, meta}]  PDFs descargados localmente
    demand_pdf: str = ""                                # ruta del PDF de la demanda (documento principal)
    nuevos: int = 0                                     # nº de trámites nuevos detectados en esta corrida
    error: str = ""


class CausaScraper(ABC):
    competencia_codigo: str = ""

    @abstractmethod
    def scrape(self, *, corte_pjud: str, tribunal_pjud: str, libro_pjud: str,
               rol: int, anio: int, download_dir: str) -> ScrapeResult:
        """Consulta una causa en PJUD y devuelve su contenido + PDFs descargados."""
        raise NotImplementedError
