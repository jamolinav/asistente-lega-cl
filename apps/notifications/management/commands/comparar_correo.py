"""Compara el correo que envió v1 (real, leído de su base) con el digest que genera v2,
LADO A LADO en un HTML. Sirve para validar la notificación de v1 y ver las mejoras de v2.

Cómo se replica "lo nuevo" sin historia precargada en v2: se toman los trámites desde la fecha
de la última revisión de v1 (`--desde`), que son exactamente los que v1 detectó como nuevos.

Uso:
  export V1_DATABASE_URL="postgresql://user:pass@host:5432/db"
  python manage.py comparar_correo --rit C-6129-2022 --user e.tobar1996@gmail.com --desde 16/06/2026 --out comparacion.html
"""
import os

from django.core.management.base import BaseCommand, CommandError


def _esc(s):
    return str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Command(BaseCommand):
    help = "Correo real de v1 vs digest de v2 para una causa, lado a lado en HTML."

    def add_arguments(self, parser):
        parser.add_argument("--rit", required=True, help="RIT, ej C-6129-2022.")
        parser.add_argument("--user", default="", help="Usuario dueño del digest (nombre).")
        parser.add_argument("--desde", default="", help="Trámites desde esta fecha (los 'nuevos' que v1 notificó).")
        parser.add_argument("--ultimos", type=int, default=5, help="Si no usas --desde, los últimos N trámites.")
        parser.add_argument("--no-ai", action="store_true", help="No correr análisis IA en v2.")
        parser.add_argument("--v1-dsn", default="", help="Postgres de v1 (o env V1_DATABASE_URL).")
        parser.add_argument("--v1-sqlite", default="", help="SQLite de v1 (alternativa).")
        parser.add_argument("--out", default="comparacion_correo.html", help="Ruta del HTML comparativo.")

    def handle(self, *args, **o):
        import re
        from apps.notifications.preview import generar_correo_v2_multi

        v1 = self._correo_v1(o)
        # v2 debe cubrir las MISMAS causas que el correo de v1 (un digest agrupa varias causas).
        # Si v1 no se encuentra, cae al RIT pedido. Los RIT se extraen de causa_ids de v1
        # (que pueden venir con prefijo, ej "209-C-6129-2022" → C-6129-2022).
        rits = [o["rit"]]
        if v1 and v1.get("causa_ids"):
            found = re.findall(r"[A-Z]-\d+-\d+", str(v1["causa_ids"]))
            if found:
                rits = found
        v2 = generar_correo_v2_multi(rits, user_email=o["user"], desde=o["desde"],
                                     ultimos=o["ultimos"], no_ai=o["no_ai"])
        if v2 is None:
            raise CommandError(f"No encontré en v2 ninguna de las causas: {', '.join(rits)}")

        with open(o["out"], "w", encoding="utf-8") as fh:
            fh.write(self._render(o["rit"], v1, v2))
        self.stdout.write(self.style.SUCCESS(
            f"Comparación escrita en {o['out']} (ábrela en el navegador). "
            f"v1: {(str(v1.get('causas_count')) + ' causa(s)') if v1 else 'NO encontrado'} · "
            f"v2: {len(v2['causas'])} causa(s), {v2['n']} trámite(s)."))

    def _correo_v1(self, o):
        """Lee de v1 la última notificación enviada que incluya este RIT (subject + message)."""
        dsn = o["v1_dsn"] or os.getenv("V1_DATABASE_URL", "")
        con = None
        try:
            if dsn:
                try:
                    import psycopg
                except ImportError:
                    import psycopg2 as psycopg
                con = psycopg.connect(dsn)
            elif o["v1_sqlite"]:
                import sqlite3
                con = sqlite3.connect(f"file:{os.path.abspath(o['v1_sqlite'])}?mode=ro", uri=True)
            else:
                self.stderr.write(self.style.WARNING("Sin conexión a v1 (--v1-dsn / V1_DATABASE_URL): solo muestro v2."))
                return None
            cur = con.cursor()
            cur.execute("SELECT sent_at, subject, message, causa_ids, causas_count "
                        "FROM civil_notificationsentlog ORDER BY sent_at DESC")
            rit = o["rit"].strip().lower()
            for sent_at, subject, message, cids, ccount in cur.fetchall():
                if rit in (str(cids) or "").lower():
                    return {"sent_at": sent_at, "subject": subject, "message": message,
                            "causa_ids": cids, "causas_count": ccount}
            return None
        except Exception as exc:  # noqa: BLE001
            self.stderr.write(self.style.WARNING(f"No pude leer la notificación de v1: {exc}"))
            return None
        finally:
            if con:
                con.close()

    def _render(self, rit, v1, v2):
        n_v1 = (v1.get("causas_count") if v1 else 0) or 0
        n_v2 = len(v2.get("causas", []))
        if v1:
            msg = v1.get("message") or ""
            is_html = "<" in msg and ">" in msg and any(t in msg.lower() for t in
                                                        ("<div", "<table", "<p", "<br", "<span", "<ul"))
            body = msg if is_html else f"<pre style='white-space:pre-wrap;font-family:inherit;margin:0'>{_esc(msg)}</pre>"
            head = (f"<div style='font-weight:600'>{_esc(v1.get('subject'))}</div>"
                    f"<div style='color:#64748b;font-size:12px'>{_esc(str(v1.get('sent_at')))}</div>")
            v1_col = head + f"<div style='border:1px solid #e2e8f0;border-radius:10px;padding:12px;background:#fff;margin-top:8px'>{body}</div>"
        else:
            v1_col = ("<div style='color:#94a3b8;border:1px dashed #cbd5e1;border-radius:10px;padding:16px'>"
                      "No se encontró un correo de v1 para esta causa (revisa --v1-dsn / V1_DATABASE_URL, "
                      "o quizás v1 no la notificó).</div>")
        return (
            "<!doctype html><meta charset='utf-8'>"
            "<div style='font-family:Arial,Helvetica,sans-serif;padding:18px;color:#0f172a;background:#f8fafc'>"
            f"<h2 style='margin:0 0 4px'>Comparación de correo — {_esc(rit)}</h2>"
            f"<p style='color:#64748b;margin:0 0 16px'>Izquierda: lo que envió la versión 1 (real, "
            f"{n_v1} causa(s)). Derecha: lo que genera la versión 2 ({n_v2} causa(s), con análisis IA). "
            "Un correo agrupa varias causas, por eso ambos lados cubren el mismo conjunto.</p>"
            "<div style='display:flex;gap:18px;align-items:flex-start;flex-wrap:wrap'>"
            "<div style='flex:1;min-width:340px'>"
            "<div style='font-size:13px;font-weight:700;color:#475569;text-transform:uppercase;letter-spacing:.04em;margin-bottom:8px'>Versión 1</div>"
            f"{v1_col}</div>"
            "<div style='flex:1;min-width:340px'>"
            "<div style='font-size:13px;font-weight:700;color:#4f46e5;text-transform:uppercase;letter-spacing:.04em;margin-bottom:8px'>Versión 2</div>"
            f"<div style='color:#64748b;font-size:12px;margin-bottom:8px'>{_esc(v2['subject'])}</div>{v2['html']}</div>"
            "</div></div>")
