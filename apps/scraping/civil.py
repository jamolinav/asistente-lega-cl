"""Scraper de causas civiles con Playwright (flujo portado de la v1).

Robusto ante la inestabilidad de PJUD: si una navegación falla o la página queda
en blanco, reintenta tras una espera (configurable), sin martillar el portal.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import time
from urllib.parse import urljoin

from .base import CausaScraper, ScrapeResult

logger = logging.getLogger("scraping")


def _valid_pdf(path: str) -> bool:
    """True si el archivo ya existe en disco, no está vacío y empieza con la firma
    %PDF. Los PDFs se guardan solo cuando la descarga vino completa y validada
    (`r.content[:4] == b'%PDF'`), así que un archivo en disco = documento íntegro.
    Como el nombre es estable y direccionado por contenido (md5 del token del doc),
    un archivo existente corresponde al MISMO documento inmutable → no re-descargar."""
    try:
        if os.path.getsize(path) <= 0:
            return False
        with open(path, "rb") as fh:
            return fh.read(4) == b"%PDF"
    except OSError:
        return False


PJUD_URL = "https://oficinajudicialvirtual.pjud.cl/indexN.php"

BTN_CONSULTA_CAUSAS = "/html/body/div[9]/div/section[1]/div/div[2]/div/div[3]/div/button"
NO_RESULTS_CELL = "/html/body/div[1]/div/div[2]/div[2]/div[1]/div/section/div[1]/div/div[2]/div[1]/div[4]/div/div/table/tbody/tr/td"
DETALLE_LINK = "/html/body/div[1]/div/div[2]/div[2]/div[1]/div/section/div[1]/div/div[2]/div[1]/div[4]/div/div/table/tbody/tr[1]/td[1]/a"
MODAL_CERRAR = '//*[@id="modalDetalleCivil"]/div/div/div[1]/button'  # X del modal de detalle (si hay)
BTN_LIMPIAR = "#btnConLimpiar"  # botón "Limpiar": resetea los combos del formulario de búsqueda
CARATULADO = '//*[@id="verDetalle"]/tr[1]/td[4]'

FECHA_ING = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[1]/table[1]/tbody/tr[1]/td[2]'
ESTADO_ADM = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[1]/table[1]/tbody/tr[2]/td[1]'
PROC = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[1]/table[1]/tbody/tr[2]/td[2]'
UBICACION = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[1]/table[1]/tbody/tr[2]/td[3]'
ESTADO_PROC = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[1]/table[1]/tbody/tr[3]/td[1]'
ETAPA = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[1]/table[1]/tbody/tr[3]/td[2]'

DEMANDA_LINK = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[1]/table[2]/tbody/tr/td[1]/form/a'
TAB_HISTORIAL = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[3]/ul/li[1]/a'
TAB_LITIGANTES = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[3]/ul/li[2]/a'
TAB_NOTIFICACIONES = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[3]/ul/li[3]/a'
TAB_ESCRITOS = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[3]/ul/li[4]/a'
TAB_EXHORTOS = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[3]/ul/li[5]/a'
TABLA_HISTORIA = '//*[@id="historiaCiv"]/div/div/table'
TABLA_LITIGANTES = '//*[@id="litigantesCiv"]/div/div/table'
TABLA_NOTIFICACIONES = '//*[@id="notificacionesCiv"]/div/div/table'
TABLA_ESCRITOS = '//*[@id="escritosCiv"]/div/div/table'
TABLA_EXHORTOS = '//*[@id="exhortosCiv"]/div/div/table'

# Anexos (modal aparte) y Receptor (modal aparte)
LINK_ANEXOS = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[1]/table[2]/tbody/tr/td[2]/a'
TABLA_ANEXOS = '//*[@id="modalAnexoCausaCivil"]/div/div/div[2]/div/div/div/table'
CERRAR_ANEXOS = '//*[@id="modalAnexoCausaCivil"]/div/div/div[1]/button'
LINK_RECEPTOR = '//*[@id="modalDetalleCivil"]/div/div/div[2]/div[1]/div[2]/table/tbody/tr/td[2]/a'
TABLA_RECEPTOR = '//*[@id="modalReceptorCivil"]/div/div/div[2]/div/table'
CERRAR_RECEPTOR = '//*[@id="modalReceptorCivil"]/div/div/div[3]/button'

# Selector de cuadernos (en la pestaña Historia). PJUD puede tener cuadernos con nombre
# repetido → se selecciona por ÍNDICE.
CUADERNO_SELECTORS = ["selCuaderno", "cuaderno", "sel_cuaderno"]

HEADERS = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/x-www-form-urlencoded"}

# PJUD detecta navegadores headless/automatizados → lo correcto es modo VISIBLE.
# Aun así, endurecemos el navegador para parecer un Chrome real (ayuda en ambos modos).
BROWSER_UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
LAUNCH_ARGS = ["--disable-blink-features=AutomationControlled", "--no-sandbox",
               "--start-maximized", "--disable-infobars"]
STEALTH_JS = (
    "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
    "window.chrome={runtime:{}};"
    "Object.defineProperty(navigator,'languages',{get:()=>['es-CL','es']});"
    "Object.defineProperty(navigator,'plugins',{get:()=>[1,2,3,4,5]});"
)


def _launch_browser(p, headless):
    """Lanza el navegador usando el CHROME REAL del sistema si se puede (como Selenium):
    evita el anti-bot que detecta el Chromium empaquetado de Playwright. Devuelve
    (browser, usa_chrome_real). Cae a Chromium incluido si Chrome no está disponible."""
    from django.conf import settings as _s
    channel = (getattr(_s, "SCRAPER_BROWSER_CHANNEL", "chrome") or "").strip() or None
    kwargs = dict(headless=headless, args=LAUNCH_ARGS, ignore_default_args=["--enable-automation"])
    if channel:
        try:
            b = p.chromium.launch(channel=channel, **kwargs)
            logger.info("[civil] usando navegador real del sistema: %s", channel)
            return b, True
        except Exception as exc:  # noqa: BLE001
            logger.warning("[civil] no pude usar '%s' (%s); uso el Chromium incluido.",
                           channel, str(exc).splitlines()[0])
    return p.chromium.launch(**kwargs), False


def _new_context(browser, ua=None):
    opts = dict(accept_downloads=True, locale="es-CL", viewport={"width": 1366, "height": 900})
    if ua:  # con Chrome real se usa su UA nativa (más realista); con Chromium, una UA creíble
        opts["user_agent"] = ua
    ctx = browser.new_context(**opts)
    ctx.add_init_script(STEALTH_JS)
    return ctx


def _strip_label(text: str) -> str:
    return text.split(": ", 1)[1].strip() if ": " in text else text.strip()


class ScrapeConfigError(Exception):
    """Error determinista por datos de la causa (corte/tribunal no existen en PJUD).
    NO se reintenta: reintentar no lo arregla; hay que corregir el catálogo de la causa."""


class CivilScraper(CausaScraper):
    competencia_codigo = "civil"

    def __init__(self, headless: bool = True, timeout_ms: int = 30000, max_pdfs: int = 0,
                 retries: int = 3, retry_delay: int = 30):
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.max_pdfs = max_pdfs           # 0 = todos
        self.retries = max(1, retries)
        self.retry_delay = retry_delay     # segundos entre reintentos

    # ── API pública con reintentos ────────────────────────────────────────────
    def scrape(self, *, corte_pjud, tribunal_pjud, libro_pjud, rol, anio, download_dir,
               force_refresh=False) -> ScrapeResult:
        os.makedirs(download_dir, exist_ok=True)
        last_error = ""
        for attempt in range(1, self.retries + 1):
            try:
                return self._scrape_attempt(
                    corte_pjud=corte_pjud, tribunal_pjud=tribunal_pjud, libro_pjud=libro_pjud,
                    rol=rol, anio=anio, download_dir=download_dir, force_refresh=force_refresh)
            except ScrapeConfigError as exc:  # datos de la causa ≠ PJUD → no reintentar
                logger.warning("[civil] %s", exc)
                return ScrapeResult(found=False, error=str(exc))
            except Exception as exc:  # noqa: BLE001  (PJUD inestable → reintentar)
                last_error = str(exc).splitlines()[0]
                logger.warning("[civil] intento %d/%d falló: %s", attempt, self.retries, last_error)
                if attempt < self.retries:
                    logger.warning("[civil] PJUD inestable; reintento en %ds…", self.retry_delay)
                    time.sleep(self.retry_delay)
        return ScrapeResult(found=False, error=f"Tras {self.retries} intento(s): {last_error}")

    def _scrape_attempt(self, *, corte_pjud, tribunal_pjud, libro_pjud, rol, anio, download_dir,
                        force_refresh=False) -> ScrapeResult:
        """Una pasada con navegador PROPIO (lo lanza y lo cierra). Para reusar el navegador
        entre causas (evitar el arranque en frío por causa), ver CivilSession, que mantiene
        el browser abierto y llama a los mismos `_run_steps`."""
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, real = _launch_browser(p, self.headless)
            context = _new_context(browser, ua=None if real else BROWSER_UA)
            page = context.new_page()
            page.set_default_timeout(self.timeout_ms)
            try:
                return self._run_steps(page, context, corte_pjud=corte_pjud, tribunal_pjud=tribunal_pjud,
                                       libro_pjud=libro_pjud, rol=rol, anio=anio,
                                       download_dir=download_dir, force_refresh=force_refresh)
            finally:
                context.close()
                browser.close()

    def _run_steps(self, page, context, *, corte_pjud, tribunal_pjud, libro_pjud, rol, anio,
                   download_dir, force_refresh=False) -> ScrapeResult:
        """UNA causa con navegador PROPIO: carga el portal y abre el panel cada vez. Lo usa el
        flujo de navegador-por-causa (_scrape_attempt / worker / --no-session)."""
        try:
            self._open_portal(page)
            if not self._buscar(page, "Civil", corte_pjud, tribunal_pjud, libro_pjud, rol, anio, abrir=True):
                logger.info("[civil] Causa no encontrada en PJUD.")
                return ScrapeResult()
            self._abrir_detalle(page)
            return self._leer_causa(page, context, download_dir=download_dir, force_refresh=force_refresh)
        except Exception:
            self._screenshot_error(page, download_dir)
            raise

    def _buscar_y_leer(self, page, context, *, corte_pjud, tribunal_pjud, libro_pjud, rol, anio,
                       download_dir, force_refresh=False) -> ScrapeResult:
        """UNA causa sobre una página REUSADA cuyo formulario ya está abierto y limpio (sesión
        estilo Selenium): NO recarga el portal ni reabre el panel; solo llena y busca. El reset
        (cerrar modal + 'Limpiar') lo hace la sesión DESPUÉS de leer, para la siguiente causa."""
        os.makedirs(download_dir, exist_ok=True)
        try:
            if not self._buscar(page, "Civil", corte_pjud, tribunal_pjud, libro_pjud, rol, anio, abrir=False):
                logger.info("[civil] Causa no encontrada en PJUD.")
                return ScrapeResult()
            self._abrir_detalle(page)
            return self._leer_causa(page, context, download_dir=download_dir, force_refresh=force_refresh)
        except Exception:
            self._screenshot_error(page, download_dir)
            raise

    def _screenshot_error(self, page, download_dir):
        try:
            page.screenshot(path=os.path.join(download_dir, "_error.png"), full_page=True)
            logger.warning("[civil] screenshot del error: %s/_error.png", download_dir)
        except Exception:  # noqa: BLE001
            pass

    def _leer_causa(self, page, context, *, download_dir, force_refresh=False) -> ScrapeResult:
        """Lee la causa con su modal de detalle ABIERTO: cabecera, litigantes, pestañas, historia
        de todos los cuadernos y descarga de PDFs. Común a ambos flujos (propio y sesión)."""
        result = ScrapeResult()
        result.found = True
        result.header = self._header(page)
        result.litigantes = self._litigantes(page)
        # Pestañas/modales secundarios (causa-level). Cada uno degrada solo si falla.
        result.notificaciones = self._notificaciones(page)
        result.escritos = self._escritos(page)
        result.exhortos = self._exhortos(page)
        result.anexos = self._anexos(page)        # modal aparte (se cierra solo)
        result.receptor = self._receptor(page)    # modal aparte (best-effort)

        # Demanda: si ya está en disco (y no forzamos), evita la navegación/descarga extra.
        existing_demand = os.path.join(download_dir, "demanda.pdf")
        demand_cached = (not force_refresh) and _valid_pdf(existing_demand)
        demand_path = existing_demand if demand_cached else self._descargar_demanda_click(page, download_dir)

        # Historia de CADA cuaderno (no solo el Principal).
        self._ir_tab_historia(page)
        cuadernos = self._cuadernos(page)
        descargables = []
        if not cuadernos:
            result.cuadernos = [{"nombre": "1 - Principal", "pjud_value": ""}]
            result.historia, descargables = self._historia(page, cuaderno="1 - Principal")
        else:
            result.cuadernos = [{"nombre": c["nombre"], "pjud_value": str(c["index"])} for c in cuadernos]
            for c in cuadernos:
                self._sel_cuaderno(page, c["index"])
                h, d = self._historia(page, cuaderno=c["nombre"])
                result.historia += h
                descargables += d

        cookies = {c["name"]: c["value"] for c in context.cookies()}
        demand_item = None
        if not demand_path:
            demand_item = next(
                (it for it in descargables if "ingreso demanda" in (it["tramite"].get("desc_tramite") or "").lower()),
                None) or (descargables[-1] if descargables else None)
        # PDFs de trámites (todos los cuadernos) + anexos
        result.pdf_files = self._descargar_pdfs(cookies, descargables, download_dir,
                                                demand_item=demand_item, force=force_refresh)
        result.pdf_files += self._descargar_anexos_pdfs(cookies, result.anexos, download_dir,
                                                        force=force_refresh)
        if demand_path:
            result.pdf_files.insert(0, {"path": demand_path, "meta": {
                "is_demand": True, "tramite": "Demanda", "desc_tramite": "Ingreso demanda",
                "cuaderno": "1 - Principal", "downloaded": not demand_cached}})
            result.demand_pdf = demand_path
        else:
            result.demand_pdf = next((f["path"] for f in result.pdf_files if f["meta"].get("is_demand")), "")
        logger.info("[civil] OK — %d cuaderno(s), %d trámites, %d PDFs, %d notif, %d escritos, %d exhortos, %d anexos.",
                    len(result.cuadernos), len(result.historia), len(result.pdf_files),
                    len(result.notificaciones), len(result.escritos), len(result.exhortos), len(result.anexos))
        return result

    def open_session(self) -> "CivilSession":
        """Abre una sesión que REUSA un mismo navegador entre causas (ver CivilSession)."""
        return CivilSession(self).open()

    # ── helper de diagnóstico: opciones reales de los combobox ────────────────
    def list_options(self, corte: str = None) -> dict:
        from playwright.sync_api import sync_playwright

        def _opts(page, sel):
            out = []
            for o in page.locator(f"{sel} option").all_inner_texts():
                o = o.strip()
                if o and o.lower() not in ("seleccione", "--", "seleccione...", "seleccione una opcion"):
                    out.append(o)
            return out

        with sync_playwright() as p:
            browser, real = _launch_browser(p, self.headless)
            page = _new_context(browser, ua=None if real else BROWSER_UA).new_page()
            page.set_default_timeout(self.timeout_ms)
            try:
                self._open_portal(page)
                try:
                    page.locator(f"xpath={BTN_CONSULTA_CAUSAS}").click()
                except Exception:
                    page.get_by_role("button", name="Consulta causas").first.click()
                page.wait_for_selector("#competencia")
                page.select_option("#competencia", label="Civil")
                time.sleep(1)
                page.wait_for_selector("#conCorte")
                cortes = _opts(page, "#conCorte")
                tribunales = []
                if corte:
                    page.select_option("#conCorte", label=corte)
                    time.sleep(1.5)
                    tribunales = _opts(page, "#conTribunal")
                return {"cortes": cortes, "tribunales": tribunales}
            finally:
                browser.close()

    # ── pasos ─────────────────────────────────────────────────────────────────
    def _open_portal(self, page):
        page.goto(PJUD_URL, wait_until="domcontentloaded")
        for xp in ('//*[@id="no-disponible"]/div/div/div[3]/button',
                   "/html/body/div[9]/div/footer/div[1]/div/div[4]/ul/div/div/div/div[3]/button"):
            try:
                page.locator(f"xpath={xp}").click(timeout=4000)
                logger.info("[civil] popup cerrado")
            except Exception:
                pass

    @staticmethod
    def _norm(s: str) -> str:
        """Normaliza para comparar combobox: minúsculas + espacios colapsados."""
        import re
        return re.sub(r"\s+", " ", str(s)).strip().lower()

    def _abrir_consulta(self, page):
        """Abre el panel 'Consulta de causas'. Se hace UNA vez por sesión; luego el formulario
        se reusa (se resetea con 'Limpiar' entre causa y causa)."""
        try:
            page.locator(f"xpath={BTN_CONSULTA_CAUSAS}").click()
        except Exception:
            page.get_by_role("button", name="Consulta causas").first.click()
        page.wait_for_selector("#competencia")

    def _resetear_form(self, page):
        """Deja el formulario listo para la siguiente causa (estilo Selenium): cierra el modal de
        detalle si está abierto (si la causa no tenía info, no hay modal) y pulsa 'Limpiar'."""
        try:
            page.locator(f"xpath={MODAL_CERRAR}").click(timeout=4000)
            time.sleep(0.4)
        except Exception:
            pass  # sin info → no hay modal que cerrar
        page.locator(BTN_LIMPIAR).click(timeout=8000)
        time.sleep(0.5)

    def _buscar(self, page, competencia, corte, tribunal, tipo, rol, anio, abrir=True) -> bool:
        if abrir:
            self._abrir_consulta(page)
        for sel_id, value, campo in (("competencia", competencia, "competencia"),
                                     ("conCorte", corte, "corte"),
                                     ("conTribunal", tribunal, "tribunal"),
                                     ("conTipoCausa", tipo, "tipo de causa")):
            page.wait_for_selector(f"#{sel_id}")
            options = [o.strip() for o in page.locator(f"#{sel_id} option").all_inner_texts() if o.strip()]
            # match tolerante (ignora mayúsculas/espacios) → arregla diferencias menores
            by_norm = {self._norm(o): o for o in options}
            match = by_norm.get(self._norm(value))
            if not match:
                muestra = [o for o in options if self._norm(o) not in ("seleccione", "seleccione...", "--")][:10]
                raise ScrapeConfigError(
                    f"La {campo} «{value}» no coincide con ninguna opción de PJUD. "
                    f"Opciones válidas: {muestra}")
            page.select_option(f"#{sel_id}", label=match)
            time.sleep(0.8)
        page.fill("#conRolCausa", str(rol))
        page.fill("#conEraCausa", str(anio))
        page.locator("#btnConConsulta").click()
        time.sleep(2)
        try:
            txt = page.locator(f"xpath={NO_RESULTS_CELL}").inner_text(timeout=3000)
            if "No se han encontrado resultados" in txt:
                return False
        except Exception:
            pass
        return True

    def _abrir_detalle(self, page):
        page.locator(f"xpath={DETALLE_LINK}").click()
        page.wait_for_selector('//*[@id="modalDetalleCivil"]', timeout=self.timeout_ms)
        time.sleep(1.5)

    def _header(self, page) -> dict:
        out = {}
        fields = {"caratulado": CARATULADO, "fecha_ingreso_raw": FECHA_ING, "est_adm": ESTADO_ADM,
                  "proc": PROC, "ubicacion": UBICACION, "estado_proc": ESTADO_PROC, "etapa": ETAPA}
        for key, xp in fields.items():
            try:
                raw = page.locator(f"xpath={xp}").inner_text(timeout=4000).strip()
                out[key] = raw if key == "caratulado" else _strip_label(raw)
            except Exception:
                logger.warning("[civil] no se pudo leer %s", key)
        return out

    def _litigantes(self, page) -> list:
        data = []
        try:
            page.locator(f"xpath={TAB_LITIGANTES}").click()
            time.sleep(1)
            rows = page.locator(f"xpath={TABLA_LITIGANTES}//tr")
            for i in range(rows.count()):
                cols = rows.nth(i).locator("td")
                if cols.count() >= 4:
                    data.append({
                        "participante": cols.nth(0).inner_text().strip()[:30],
                        "rut": cols.nth(1).inner_text().strip()[:15],
                        "persona": cols.nth(2).inner_text().strip()[:15],
                        "nombre_razon_social": cols.nth(3).inner_text().strip()[:200],
                    })
        except Exception as exc:
            logger.warning("[civil] litigantes: %s", exc)
        return data

    def _historia(self, page, cuaderno="1 - Principal"):
        historia, descargables = [], []
        rows = page.locator(f"xpath={TABLA_HISTORIA}//tr")
        for i in range(rows.count()):
            cols = rows.nth(i).locator("td")
            if cols.count() < 8:
                continue
            folio = " ".join(cols.nth(0).inner_text().split())
            tr = {
                "cuaderno": cuaderno, "folio": folio,
                "etapa": " ".join(cols.nth(3).inner_text().split())[:120],
                "tramite": " ".join(cols.nth(4).inner_text().split())[:120],
                "desc_tramite": " ".join(cols.nth(5).inner_text().split())[:200],
                "fec_tramite": " ".join(cols.nth(6).inner_text().split())[:60],
                "foja": None, "docs": [],
            }
            try:
                digits = "".join(ch for ch in cols.nth(7).inner_text() if ch.isdigit())
                tr["foja"] = int(digits) if digits else None
            except Exception:
                pass
            historia.append(tr)  # se conserva aunque NO tenga folio ni PDF (PJUD así lo trae)
            # TODOS los PDF del trámite: algunos traen más de uno (p. ej. el escrito + el
            # "Certificado de envío de escrito" de la Oficina Judicial Virtual). Antes solo se
            # tomaba el primero (form.first) y se perdía el resto.
            try:
                forms = cols.nth(1).locator("form")
                for fi in range(forms.count()):
                    f = forms.nth(fi)
                    action = (f.get_attribute("action") or "").strip()
                    doc_url = urljoin(page.url, action) if action else None
                    dloc = f.locator('[name="dtaDoc"]')
                    dta = dloc.first.get_attribute("value") if dloc.count() else None
                    if doc_url and dta:
                        tr["docs"].append(doc_url)
                        descargables.append({"cuaderno": cuaderno, "folio": folio, "n": fi,
                                             "doc_url": doc_url, "dtaDoc": dta, "tramite": tr})
            except Exception:
                pass
        return historia, descargables

    # ── cuadernos + pestañas/modales secundarios (port de v1) ─────────────────
    def _ir_tab_historia(self, page):
        try:
            page.locator(f"xpath={TAB_HISTORIAL}").click()
            time.sleep(1)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[civil] no pude activar tab Historia: %s", exc)

    def _cuadernos(self, page) -> list:
        """[{index, nombre}] del selector de cuadernos; [] si no existe (cuaderno único)."""
        for sel_id in CUADERNO_SELECTORS:
            try:
                loc = page.locator(f"#{sel_id}")
                if not loc.count():
                    continue
                out = []
                for i, txt in enumerate(loc.locator("option").all_inner_texts()):
                    nombre = txt.strip()
                    if nombre and self._norm(nombre) not in ("seleccione", "--", ""):
                        out.append({"index": i, "nombre": nombre[:150]})
                logger.info("[civil] cuadernos: %s", [c["nombre"] for c in out])
                return out
            except Exception:
                pass
        return []

    def _sel_cuaderno(self, page, idx: int):
        for sel_id in CUADERNO_SELECTORS:
            try:
                loc = page.locator(f"#{sel_id}")
                if not loc.count():
                    continue
                loc.select_option(index=idx)
                try:  # esperar recarga AJAX de la historia (o timeout si el cuaderno está vacío)
                    page.wait_for_selector("#historiaCiv tbody tr td", timeout=5000)
                except Exception:
                    time.sleep(1.5)
                return True
            except Exception:
                pass
        return False

    def _tabla(self, page, tab_xpath, tabla_xpath, keys, min_cols=2) -> list:
        """Genérico: clic en una pestaña y lee su tabla mapeando columnas a `keys`."""
        out = []
        try:
            page.locator(f"xpath={tab_xpath}").click()
            time.sleep(1)
            rows = page.locator(f"xpath={tabla_xpath}//tr")
            for i in range(rows.count()):
                cols = rows.nth(i).locator("td")
                n = cols.count()
                if n < min_cols:
                    continue
                row = {}
                for j, (key, limit) in enumerate(keys):
                    row[key] = (" ".join(cols.nth(j).inner_text().split())[:limit]) if j < n else ""
                out.append(row)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[civil] tabla %s: %s", tabla_xpath, exc)
        return out

    def _notificaciones(self, page) -> list:
        return self._tabla(page, TAB_NOTIFICACIONES, TABLA_NOTIFICACIONES, [
            ("rol", 30), ("estado_notif", 50), ("tipo_notif", 50), ("fecha_tramite", 60),
            ("tipo_part", 50), ("nombre", 200), ("tramite", 120), ("obs_fallida", 500)], min_cols=3)

    def _exhortos(self, page) -> list:
        return self._tabla(page, TAB_EXHORTOS, TABLA_EXHORTOS, [
            ("rol_origen", 30), ("tipo_exhorto", 120), ("rol_destino", 30), ("fecha_ordena", 60),
            ("fecha_ingresa", 60), ("tribunal_destino", 200), ("estado_exhorto", 50)], min_cols=3)

    def _escritos(self, page) -> list:
        out = []
        try:
            page.locator(f"xpath={TAB_ESCRITOS}").click()
            time.sleep(1)
            rows = page.locator(f"xpath={TABLA_ESCRITOS}//tr")
            for i in range(rows.count()):
                cols = rows.nth(i).locator("td")
                if cols.count() < 2:
                    continue
                doc = ""
                try:
                    form = cols.nth(0).locator("form")
                    if form.count():
                        action = (form.first.get_attribute("action") or "").strip()
                        doc = urljoin(page.url, action) if action else ""
                except Exception:
                    pass
                out.append({
                    "doc": doc[:2000],
                    "fecha_ingreso": " ".join(cols.nth(1).inner_text().split())[:60] if cols.count() > 1 else "",
                    "tipo_escrito": " ".join(cols.nth(2).inner_text().split())[:120] if cols.count() > 2 else "",
                    "solicitante": " ".join(cols.nth(3).inner_text().split())[:200] if cols.count() > 3 else "",
                })
        except Exception as exc:  # noqa: BLE001
            logger.warning("[civil] escritos: %s", exc)
        return out

    def _anexos(self, page) -> list:
        """Abre el modal de Anexos, lee la tabla (con form de descarga) y lo cierra."""
        out = []
        try:
            link = page.locator(f"xpath={LINK_ANEXOS}")
            if not link.count():
                return out
            link.first.click()
            time.sleep(1)
            rows = page.locator(f"xpath={TABLA_ANEXOS}//tr")
            for i in range(rows.count()):
                cols = rows.nth(i).locator("td")
                if cols.count() < 2:
                    continue
                doc_url, dta = "", None
                try:
                    form = cols.nth(0).locator("form")
                    if form.count():
                        action = (form.first.get_attribute("action") or "").strip()
                        doc_url = urljoin(page.url, action) if action else ""
                        dta_loc = form.first.locator('[name="dtaDoc"]')
                        dta = dta_loc.first.get_attribute("value") if dta_loc.count() else None
                except Exception:
                    pass
                out.append({
                    "doc_url": doc_url[:2000], "dtaDoc": dta,
                    "fecha": " ".join(cols.nth(1).inner_text().split())[:60] if cols.count() > 1 else "",
                    "referencia": " ".join(cols.nth(2).inner_text().split())[:255] if cols.count() > 2 else "",
                })
        except Exception as exc:  # noqa: BLE001
            logger.warning("[civil] anexos: %s", exc)
        finally:
            try:
                page.locator(f"xpath={CERRAR_ANEXOS}").click(timeout=3000)
                time.sleep(0.5)
            except Exception:
                pass
        return out

    def _receptor(self, page) -> list:
        """Abre el modal de Información de receptor (best-effort), lee la tabla y lo cierra."""
        out = []
        try:
            link = page.locator(f"xpath={LINK_RECEPTOR}")
            if not link.count():
                return out
            link.first.click()
            time.sleep(1)
            rows = page.locator(f"xpath={TABLA_RECEPTOR}//tr")
            for i in range(rows.count()):
                cols = rows.nth(i).locator("td")
                if cols.count() < 2:
                    continue
                out.append({
                    "datos_retiro": " ".join(cols.nth(0).inner_text().split())[:500],
                    "fecha_retiro": " ".join(cols.nth(1).inner_text().split())[:60] if cols.count() > 1 else "",
                    "estado": " ".join(cols.nth(2).inner_text().split())[:50] if cols.count() > 2 else "",
                })
        except Exception as exc:  # noqa: BLE001
            logger.warning("[civil] receptor: %s", exc)
        finally:
            try:
                page.locator(f"xpath={CERRAR_RECEPTOR}").click(timeout=3000)
                time.sleep(0.5)
            except Exception:
                pass
        return out

    def _descargar_demanda_click(self, page, download_dir):
        """Descarga autoritativa de la demanda.

        PJUD/Chrome abre el PDF en una PESTAÑA NUEVA (lo muestra inline) en vez de
        descargarlo. En lugar de forzar la preferencia de Chrome (que Playwright no
        expone como Selenium), capturamos esa pestaña, tomamos la URL del PDF y lo
        bajamos con las cookies de la sesión. Si además gatillara una descarga real
        (navegador configurado para bajar PDFs), también la tomamos.
        """
        import httpx

        try:
            link = page.locator(f"xpath={DEMANDA_LINK}")
            if not link.count():
                logger.warning("[civil] enlace de demanda no encontrado")
                return None
            path = os.path.join(download_dir, "demanda.pdf")
            popup = None
            try:
                with page.context.expect_page(timeout=15000) as pop:
                    link.first.click()
                popup = pop.value
            except Exception:
                # ¿gatilló una descarga real en vez de abrir pestaña? intentamos tomarla
                try:
                    with page.expect_download(timeout=4000) as dl:
                        link.first.click()
                    dl.value.save_as(path)
                    logger.warning("[civil] demanda descargada (descarga directa): %s", path)
                    return path
                except Exception:
                    return None

            try:
                popup.wait_for_load_state("domcontentloaded", timeout=10000)
            except Exception:
                pass
            url = popup.url
            try:
                popup.close()
            except Exception:
                pass
            if not url or "docu" not in url:
                logger.warning("[civil] demanda: la pestaña no expuso una URL de documento (%s)", url)
                return None

            cookies = {c["name"]: c["value"] for c in page.context.cookies()}
            with httpx.Client(cookies=cookies, headers={"User-Agent": HEADERS["User-Agent"]},
                              timeout=60, follow_redirects=True) as client:
                r = client.get(url)
            if r.status_code == 200 and r.content[:4] == b"%PDF":
                with open(path, "wb") as fh:
                    fh.write(r.content)
                logger.warning("[civil] demanda descargada (pestaña→cookies): %s", path)
                return path
            logger.warning("[civil] demanda: la pestaña no entregó PDF (status=%s ct=%s)",
                           r.status_code, r.headers.get("content-type", ""))
            return None
        except Exception as exc:  # noqa: BLE001
            logger.warning("[civil] demanda click falló (%s); uso el trámite de ingreso", exc)
            return None

    def _descargar_pdfs(self, cookies, descargables, download_dir, demand_item=None, force=False) -> list:
        """Descarga los PDFs de los trámites. INCREMENTAL: si el PDF ya está en disco
        (nombre estable, direccionado por contenido) y es válido, NO lo re-descarga
        (`meta["downloaded"]=False`) — así una revisión de causa sin cambios no vuelve a
        bajar ~95 PDFs ni golpea PJUD. `force=True` re-descarga todo (reproceso/baseline)."""
        import hashlib

        import httpx

        def _meta(it, is_dem, downloaded):
            m = dict(it["tramite"]); m["is_demand"] = is_dem
            m["doc_n"] = it.get("n", 0)  # 0 = principal del trámite; 1+ = certificado/anexo
            m["downloaded"] = downloaded
            return m

        files = []
        others = [it for it in descargables if it is not demand_item]
        if self.max_pdfs:
            others = others[: self.max_pdfs]
        plan = ([(demand_item, True)] if demand_item else []) + [(it, False) for it in others]
        # Resuelve nombres primero y separa lo que ya está en disco de lo que hay que bajar.
        targets = []
        for it, is_dem in plan:
            # nombre namespaced por CUADERNO (los folios se repiten entre cuadernos)
            cad = "".join(ch for ch in (it.get("cuaderno") or "") if ch.isalnum())[:24] or "ppal"
            stem = "".join(c for c in (it.get("folio") or "") if c.isalnum()) or "sf"  # sf = sin folio
            # id ESTABLE del documento (un trámite puede traer varios PDF y los folios se
            # repiten o vienen vacíos): evita colisiones de nombre y sobrescribe al re-scrapear.
            docid = hashlib.md5((it.get("dtaDoc") or "").encode()).hexdigest()[:8]
            fname = "demanda.pdf" if is_dem else f"{cad}_folio_{stem}_{docid}.pdf"
            path = os.path.join(download_dir, fname)
            if not force and _valid_pdf(path):  # ya en disco → no golpear PJUD
                files.append({"path": path, "meta": _meta(it, is_dem, downloaded=False)})
            else:
                targets.append((it, is_dem, path))

        n_cached = len(files)
        if not targets:  # nada nuevo que bajar → ni abrimos conexión
            logger.info("[civil] PDFs sin cambios: %d en disco, 0 descargas.", n_cached)
            return files

        ok = 0
        with httpx.Client(cookies=cookies, headers=HEADERS, timeout=60, follow_redirects=True) as client:
            for it, is_dem, path in targets:
                try:
                    r = client.post(it["doc_url"], data={"dtaDoc": it["dtaDoc"]})
                    if r.status_code == 200 and r.content[:4] == b"%PDF":
                        with open(path, "wb") as fh:
                            fh.write(r.content)
                        files.append({"path": path, "meta": _meta(it, is_dem, downloaded=True)})
                        ok += 1
                    else:
                        logger.warning("[civil] PDF folio=%s status=%s ct=%s url=%s",
                                       it["folio"], r.status_code, r.headers.get("content-type", ""), it["doc_url"])
                except Exception as exc:
                    logger.warning("[civil] error folio=%s: %s | url=%s", it["folio"], exc, it["doc_url"])
        logger.info("[civil] PDFs: %d descargado(s), %d ya en disco.", ok, n_cached)
        return files

    def _descargar_anexos_pdfs(self, cookies, anexos, download_dir, force=False) -> list:
        """Descarga los PDFs de los anexos (doc_url + dtaDoc). Incremental: salta los que
        ya están en disco (salvo force), marcando meta["downloaded"]."""
        import httpx

        def _ameta(a, i, downloaded):
            return {"is_demand": False, "cuaderno": "Anexos", "tramite": "Anexo",
                    "desc_tramite": a.get("referencia", ""), "fec_tramite": a.get("fecha", ""),
                    "folio": f"anexo-{i}", "downloaded": downloaded}

        files = []
        items = [a for a in (anexos or []) if a.get("doc_url") and a.get("dtaDoc")]
        if self.max_pdfs:
            items = items[: self.max_pdfs]
        pending = []
        for i, a in enumerate(items, 1):
            path = os.path.join(download_dir, f"anexo_{i}.pdf")
            if not force and _valid_pdf(path):
                files.append({"path": path, "meta": _ameta(a, i, downloaded=False)})
            else:
                pending.append((i, a, path))
        if not pending:
            return files
        with httpx.Client(cookies=cookies, headers=HEADERS, timeout=60, follow_redirects=True) as client:
            for i, a, path in pending:
                try:
                    r = client.post(a["doc_url"], data={"dtaDoc": a["dtaDoc"]})
                    if r.status_code == 200 and r.content[:4] == b"%PDF":
                        with open(path, "wb") as fh:
                            fh.write(r.content)
                        files.append({"path": path, "meta": _ameta(a, i, downloaded=True)})
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[civil] error anexo %d: %s", i, exc)
        return files


class CivilSession:
    """Sesión de scraping que REUSA un mismo navegador (Chrome real) entre causas — elimina el
    arranque en frío de Chrome por causa, que es el grueso de la pausa.

    CLAVE: TODO Playwright corre en un HILO dedicado. Si se comparte el hilo con el ORM de
    Django, el loop asyncio (sync) de Playwright queda en mal estado cuando entre causa y causa
    corre el ORM, y la 2ª causa (e incluso un navegador recién relanzado) se cuelga al clickear.
    Aislando Playwright en su hilo, el hilo principal hace el ORM tranquilo y la sesión sobrevive
    causa tras causa. Reusa UNA sola página (estilo Selenium): el portal y el panel de búsqueda se
    abren una vez, y entre causa y causa se cierra el modal y se pulsa 'Limpiar' (sin recargar el
    portal — recargarlo confunde a la SPA de PJUD). El runner recicla cada N y ante error.
    """
    codigo = "civil"

    def __init__(self, scraper: "CivilScraper"):
        self.s = scraper
        self._req = queue.Queue()
        self._resp = queue.Queue()
        self._thread = None

    def open(self) -> "CivilSession":
        self._req = queue.Queue()
        self._resp = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="civil-session", daemon=True)
        self._thread.start()
        kind, payload = self._resp.get()  # espera a que el navegador esté listo (o falle)
        if kind == "fatal":
            self._thread = None
            raise payload
        return self

    def _run(self):
        """Vive enteramente en el hilo dedicado: aquí —y SOLO aquí— corre Playwright. Reusa UNA
        sola página entre causas (estilo Selenium): carga el portal y abre el panel de búsqueda
        UNA vez; entre causa y causa cierra el modal y pulsa 'Limpiar' (sin recargar el portal)."""
        from playwright.sync_api import sync_playwright
        p = browser = context = page = None
        try:
            p = sync_playwright().start()
            browser, real = _launch_browser(p, self.s.headless)
            context = _new_context(browser, ua=None if real else BROWSER_UA)
            page = context.new_page()
            page.set_default_timeout(self.s.timeout_ms)
            self.s._open_portal(page)
            self.s._abrir_consulta(page)  # panel de búsqueda abierto UNA vez; luego se reusa
        except Exception as exc:  # noqa: BLE001  no se pudo abrir el navegador/portal
            for fn in (lambda: page and page.close(), lambda: context and context.close(),
                       lambda: browser and browser.close(), lambda: p and p.stop()):
                try: fn()
                except Exception: pass  # noqa: E722
            self._resp.put(("fatal", exc))
            return
        self._resp.put(("ready", None))
        while True:
            req = self._req.get()
            if req is None:  # señal de cierre
                break
            ok = False
            try:
                res = self.s._buscar_y_leer(page, context, **req)
                self._resp.put(("ok", res)); ok = True
            except ScrapeConfigError as exc:  # datos ≠ PJUD → no reintentar
                logger.warning("[civil] %s", exc)
                self._resp.put(("ok", ScrapeResult(found=False, error=str(exc)))); ok = True
            except Exception as exc:  # noqa: BLE001  PJUD/navegador inestable → el runner recicla
                self._resp.put(("err", exc))
            if ok:  # dejar el formulario listo para la siguiente causa
                try:
                    self.s._resetear_form(page)
                except Exception as exc:  # noqa: BLE001  si no se pudo limpiar, recarga el portal
                    logger.warning("[civil] reset falló (%s); recargo el portal",
                                   str(exc).splitlines()[0])
                    try:
                        self.s._open_portal(page); self.s._abrir_consulta(page)
                    except Exception:  # noqa: BLE001
                        pass
        for fn in (lambda: page and page.close(), lambda: context and context.close(),
                   lambda: browser and browser.close(), lambda: p and p.stop()):
            try: fn()
            except Exception: pass  # noqa: E722

    def scrape(self, *, corte_pjud, tribunal_pjud, libro_pjud, rol, anio, download_dir,
               force_refresh=False) -> ScrapeResult:
        """Encola la causa al hilo del navegador y espera el ScrapeResult. Una excepción real
        del scrape se re-lanza acá (en el hilo principal) para que el runner recicle la sesión."""
        os.makedirs(download_dir, exist_ok=True)
        self._req.put(dict(corte_pjud=corte_pjud, tribunal_pjud=tribunal_pjud, libro_pjud=libro_pjud,
                           rol=rol, anio=anio, download_dir=download_dir, force_refresh=force_refresh))
        kind, payload = self._resp.get()
        if kind == "err":
            raise payload
        return payload

    def recycle(self) -> "CivilSession":
        self.close()
        return self.open()

    def close(self):
        t = self._thread
        if t is not None:
            try:
                self._req.put(None)  # pide cierre ordenado del hilo (cierra navegador adentro)
            except Exception:  # noqa: BLE001
                pass
            t.join(timeout=60)
        self._thread = None
