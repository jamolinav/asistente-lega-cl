"""Audita la app v2 (BD actual) contra la base de datos de v1, para verificar que v2 tiene la
MISMA información que v1: mismas causas y mismos trámites por causa.

v1 corre sobre Postgres remoto (mismo esquema Django: civil_causa → civil_cuaderno →
civil_historia, correos en civil_notificationsentlog). Lee v1 en SOLO LECTURA. Compara por
llave natural (tipo-rol-año, ej C-6129-2022), independiente del formato del RIT.

Conexión a v1 (una de las dos):
  --v1-dsn "postgresql://usuario:clave@host:5432/nombre_db"   (o variable de entorno V1_DATABASE_URL)
  --v1-sqlite /ruta/db.sqlite3                                 (si fuera SQLite)

Uso:
  export V1_DATABASE_URL="postgresql://user:pass@host:5432/db"
  python manage.py auditar_vs_v1 --user e.tobar1996@gmail.com --out auditoria.csv
"""
import csv as csvmod
import os
from collections import Counter

from django.core.management.base import BaseCommand, CommandError

# Consultas SQL a v1 (estándar, sirven en Postgres y SQLite; sin parámetros).
Q_LIBROS = "SELECT id, nombre FROM civil_librotipo"
Q_CAUSAS = "SELECT rit, rol, anio, tipo_id, caratulado, status FROM civil_causa"
Q_FOLIOS = ("SELECT cu.causa_id, h.folio FROM civil_historia h "
            "JOIN civil_cuaderno cu ON cu.id = h.cuaderno_id")
Q_NOTIFS = ("SELECT sent_at, subject, causas_count, causa_ids "
            "FROM civil_notificationsentlog ORDER BY sent_at DESC LIMIT 10")


class Command(BaseCommand):
    help = "Compara causas y trámites entre v1 (Postgres/SQLite) y v2 (BD actual)."

    def add_arguments(self, parser):
        parser.add_argument("--v1-dsn", default="", help="DSN/URL Postgres de v1 (o env V1_DATABASE_URL).")
        parser.add_argument("--v1-sqlite", default="", help="Ruta a un db.sqlite3 de v1 (alternativa).")
        parser.add_argument("--user", default="", help="Email: acota v2 a las causas de ese usuario.")
        parser.add_argument("--v1-user", default="", help="Usuario en v1 (email O username) si difiere "
                            "del de v2; por defecto usa el mismo valor de --user. Vacío = todas las causas de v1.")
        parser.add_argument("--out", default="", help="Ruta CSV para volcar la tabla completa.")

    # ── conexión a v1 ──
    def _v1_cursor(self, o):
        dsn = o["v1_dsn"] or os.getenv("V1_DATABASE_URL", "")
        if dsn:
            try:
                import psycopg  # v2 ya lo trae (psycopg3)
            except ImportError:
                import psycopg2 as psycopg  # fallback
            con = psycopg.connect(dsn)
            return con, con.cursor()
        if o["v1_sqlite"]:
            if not os.path.exists(o["v1_sqlite"]):
                raise CommandError(f"No existe el SQLite: {o['v1_sqlite']}")
            import sqlite3
            con = sqlite3.connect(f"file:{os.path.abspath(o['v1_sqlite'])}?mode=ro", uri=True)
            return con, con.cursor()
        raise CommandError("Indica la conexión a v1: --v1-dsn (Postgres) o --v1-sqlite, "
                           "o exporta V1_DATABASE_URL.")

    def handle(self, *args, **o):
        v1_user = o["v1_user"] or o["user"]
        con, cur = self._v1_cursor(o)
        try:
            v1 = self._read_v1(cur, v1_user)
            notifs = self._read_notifs(cur)
        finally:
            con.close()
        v2 = self._read_v2(o["user"])

        keys = sorted(set(v1) | set(v2))
        only_v1 = only_v2 = mismatch = igual = 0
        rows = []
        for k in keys:
            a, b = v1.get(k), v2.get(k)
            n1, n2 = len(a["folios"]) if a else 0, len(b["folios"]) if b else 0
            if a and not b:
                diag = "FALTA_EN_V2"; only_v1 += 1
            elif b and not a:
                diag = "extra_en_v2"; only_v2 += 1
            elif n1 != n2:
                diag = "DIF_TRAMITES"; mismatch += 1
            else:
                diag = "ok"; igual += 1
            falt = extra = ""
            if a and b and n1 != n2:
                falt = ",".join(str(x) for x in sorted(set(a["folios"]) - set(b["folios"]))[:60])
                extra = ",".join(str(x) for x in sorted(set(b["folios"]) - set(a["folios"]))[:60])
            rows.append({"causa": k, "caratula": (a or b).get("caratulado", ""),
                         "tramites_v1": n1, "tramites_v2": n2,
                         "estado_v1": (a or {}).get("status", "—"),
                         "estado_v2": (b or {}).get("status", "—"), "diagnostico": diag,
                         "folios_faltan_en_v2": falt, "folios_extra_en_v2": extra})

        self.stdout.write(self.style.MIGRATE_HEADING("\n=== AUDITORÍA v1 vs v2 ==="))
        self.stdout.write(f"Causas en v1: {len(v1)}   |   Causas en v2: {len(v2)}")
        self.stdout.write(self.style.SUCCESS(f"Coinciden (mismo nº de trámites): {igual}"))
        self.stdout.write(self.style.WARNING(f"Con diferencia de trámites: {mismatch}"))
        self.stdout.write(self.style.ERROR(f"Solo en v1 (faltan en v2): {only_v1}"))
        self.stdout.write(f"Solo en v2 (extra): {only_v2}")
        self.stdout.write(f"\nEstados v1: {dict(Counter(x['status'] for x in v1.values()))}")
        self.stdout.write(f"Estados v2: {dict(Counter(x['status'] for x in v2.values()))}")

        diffs = [r for r in rows if r["diagnostico"] != "ok"]
        if diffs:
            self.stdout.write(self.style.WARNING(f"\n— {len(diffs)} causa(s) con diferencias —"))
            for r in diffs:
                self.stdout.write(f"  [{r['diagnostico']}] {r['causa']} ({r['caratula'][:40]}): "
                                  f"v1={r['tramites_v1']} / v2={r['tramites_v2']} trámites "
                                  f"(estado v1={r['estado_v1']} · v2={r['estado_v2']})")
                k = r["causa"]
                if k in v1 and k in v2:
                    falt = sorted(set(v1[k]["folios"]) - set(v2[k]["folios"]))[:15]
                    extra = sorted(set(v2[k]["folios"]) - set(v1[k]["folios"]))[:15]
                    if falt:
                        self.stdout.write(f"      folios en v1 que faltan en v2: {falt}")
                    if extra:
                        self.stdout.write(f"      folios en v2 que no están en v1: {extra}")
        else:
            self.stdout.write(self.style.SUCCESS("\n✅ Todas las causas tienen el mismo nº de trámites en v1 y v2."))

        if notifs:
            self.stdout.write(self.style.MIGRATE_HEADING("\n— Últimas notificaciones ENVIADAS por v1 (cruza a mano) —"))
            for sent_at, subject, n, cids in notifs:
                self.stdout.write(f"  {sent_at} · {n} causa(s) · {str(subject)[:70]} · {str(cids)[:80]}")

        if o["out"]:
            with open(o["out"], "w", newline="", encoding="utf-8") as fh:
                w = csvmod.DictWriter(fh, fieldnames=["causa", "caratula", "tramites_v1", "tramites_v2",
                                                      "estado_v1", "estado_v2", "diagnostico",
                                                      "folios_faltan_en_v2", "folios_extra_en_v2"])
                w.writeheader()
                w.writerows(rows)
            self.stdout.write(self.style.SUCCESS(f"\nCSV escrito: {o['out']} ({len(rows)} filas)"))

    # ── lectura v1 ──
    def _read_v1(self, cur, user=""):
        cur.execute(Q_LIBROS)
        libros = {row[0]: row[1] for row in cur.fetchall()}

        keep_rits = None
        if user:  # acota a las causas seguidas por ese usuario en v1 (match por email O username)
            u = user.strip().lower()
            cur.execute("SELECT cu.causa_id, au.email, au.username FROM civil_causa_usuarios cu "
                        "JOIN auth_user au ON au.id = cu.user_id")
            keep_rits = {rit for rit, email, uname in cur.fetchall()
                         if (email or "").strip().lower() == u or (uname or "").strip().lower() == u}

        cur.execute(Q_CAUSAS)
        out, rit2key = {}, {}
        for rit, rol, anio, tipo_id, carat, status in cur.fetchall():
            if keep_rits is not None and rit not in keep_rits:
                continue
            key = f"{libros.get(tipo_id, '?')}-{rol}-{anio}"
            out[key] = {"rit": rit, "caratulado": carat or "", "status": status or "", "folios": []}
            rit2key[rit] = key
        cur.execute(Q_FOLIOS)
        for causa_rit, folio in cur.fetchall():
            k = rit2key.get(causa_rit)
            if k:
                out[k]["folios"].append(folio)
        return out

    def _read_notifs(self, cur):
        try:
            cur.execute(Q_NOTIFS)
            return cur.fetchall()
        except Exception:
            return []

    # ── lectura v2 (ORM) ──
    def _read_v2(self, user_email):
        from apps.causas.models import Causa, Historia
        qs = Causa.objects.select_related("libro_tipo").all()
        if user_email:
            from django.contrib.auth import get_user_model
            u = get_user_model().objects.filter(email=user_email.strip().lower()).first()
            if not u:
                raise CommandError(f"Usuario no encontrado en v2: {user_email}")
            qs = qs.filter(usuarios=u)
        out = {}
        for c in qs:
            key = f"{c.libro_tipo.nombre}-{c.rol}-{c.anio}"
            folios = list(Historia.objects.filter(cuaderno__causa=c).values_list("folio", flat=True))
            out[key] = {"rit": c.rit, "caratulado": c.caratulado or "", "status": c.status, "folios": folios}
        return out
