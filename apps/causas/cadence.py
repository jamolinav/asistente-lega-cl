"""Cadencia de actualización + COBRO POR USUARIO (desacoplado del scrape físico).

Modelo (decisión del usuario): la causa es global/compartida. El procesamiento físico
se hace UNA sola vez (deduplicado), pero cada seguidor paga su actualización según SU
propia frecuencia, aunque el scrape lo gatille un tercero.

Regla por causa, en cada corrida:
  - Un seguidor está "due" de cobro si pasó su intervalo desde `last_billed_at`.
  - Si algún due necesita datos más frescos que su cadencia (la causa está más vieja que
    su intervalo) → se scrapea la causa UNA vez.
  - Luego se cobra a cada due cuyos datos quedaron "servidos frescos" para su cadencia
    (recién scrapeados o ya frescos por la cadencia de otro). Si no se pudo refrescar
    (p. ej. PJUD caído) NO se cobra y se reintenta en la próxima corrida.

Ejemplo: A=diario gatilla scrapes y paga diario; B=semanal paga su update semanal aunque
el dato ya esté fresco por A (beneficio: datos más frescos de lo que pagó, pero no gratis).
"""
from __future__ import annotations

import os
import time
from datetime import timedelta

from django.utils import timezone

_FREQ = {
    "daily": timedelta(days=1),
    "weekly": timedelta(weeks=1),
    "biweekly": timedelta(weeks=2),
    "monthly": timedelta(days=30),
}


def _interval(freq: str) -> timedelta:
    return _FREQ.get(freq, timedelta(weeks=1))


def _within(last_dt, freq: str, now) -> bool:
    """True si `last_dt` está dentro del intervalo de la frecuencia (datos 'frescos')."""
    return last_dt is not None and (now - last_dt) < _interval(freq)


def due_causas(now=None, default_freq: str = "weekly", limit: int | None = None) -> list:
    """Causas que toca actualizar según la frecuencia más corta entre sus seguidores.
    (Selección de SCRAPE; el cobro por usuario lo hace run_due_updates.)"""
    from apps.causas.models import Causa
    from apps.notifications.models import CausaUserSettings

    now = now or timezone.now()
    out = []
    qs = Causa.objects.filter(usuarios__isnull=False).exclude(status="processing").distinct()
    for causa in qs:
        freqs = list(CausaUserSettings.objects.filter(causa=causa).values_list("update_frequency", flat=True))
        active = [f for f in freqs if f != "never"]
        if freqs and not active:
            continue
        freq = min(active, key=lambda f: _interval(f)) if active else default_freq
        # 'Revisada' = last_scraped_at (incluye 'sin info'); evita re-consultar lo ya revisado.
        if not _within(causa.last_scraped_at, freq, now):
            out.append(causa)
            if limit and len(out) >= limit:
                break
    return out


def run_due_updates(*, now=None, max_causas: int | None = None, do_scrape: bool = True,
                    do_bill: bool = True, embedder=None, headless=None,
                    dry_run: bool = False, user=None, force: bool = False,
                    reporter=None, shard=None, session_batch: int | None = None,
                    use_session: bool = True, min_refresh_seconds: int | None = None) -> dict:
    """Procesa y COBRA por cadencia. Devuelve un resumen contable.

    Cada seguidor paga su actualización según su frecuencia; el scrape se hace una sola
    vez por causa cuando algún due lo necesita. `user` acota a un usuario; `force` ignora
    la cadencia y revisa TODAS sus causas ahora (útil para chequear/probar bajo demanda).
    """
    from django.conf import settings as dj
    from apps.accounts.services import get_or_create_primary_org
    from apps.billing.services import InsufficientCredit, charge
    from apps.notifications.models import CausaUserSettings

    now = now or timezone.now()
    res = {"causas": 0, "scraped": 0, "scrape_failed": 0, "charged": 0,
           "skipped_credit": 0, "not_refreshed": 0}

    # Seguidores "due" de cobro, agrupados por causa.
    due_by_causa: dict[int, list] = {}
    qs = CausaUserSettings.objects.exclude(update_frequency="never").select_related("causa", "user")
    if user is not None:
        qs = qs.filter(user=user)
    for s in qs:
        if force or s.last_billed_at is None or (now - s.last_billed_at) >= _interval(s.update_frequency):
            due_by_causa.setdefault(s.causa_id, []).append(s)

    # Sharding opcional: reparte las causas entre procesos (corre i/N en terminales aparte).
    if shard:
        try:
            si, sn = str(shard).split("/")
            shard_i, shard_n = int(si), int(sn)
        except Exception:
            raise ValueError(f"--shard inválido: {shard!r} (usa i/N, ej 0/2)")
        if not (0 <= shard_i < shard_n):
            raise ValueError(f"--shard fuera de rango: {shard} (debe ser 0 ≤ i < N)")
        due_by_causa = {cid: v for cid, v in due_by_causa.items() if cid % shard_n == shard_i}

    if session_batch is None:
        session_batch = int(getattr(dj, "SCRAPER_SESSION_BATCH", 10))
    session_batch = max(1, session_batch)
    if headless is None:  # resolver acá: la sesión abre el navegador con este valor
        headless = getattr(dj, "SCRAPER_HEADLESS", False)

    if use_session and do_scrape and not dry_run:
        # Red de seguridad: CivilSession ya corre Playwright en un hilo aparte, pero por si
        # alguna consulta ORM quedara bajo un loop asyncio evitamos SynchronousOnlyOperation.
        # Seguro en ESTE proceso (comando/worker sync, nunca el server web).
        os.environ["DJANGO_ALLOW_ASYNC_UNSAFE"] = "1"

    def _say(msg):
        if reporter:
            reporter(msg)

    total = min(len(due_by_causa), max_causas) if max_causas else len(due_by_causa)
    _say(f"Causas a revisar: {total}" + (" (dry-run)" if dry_run else ""))

    count = 0
    sess = None          # navegador REUSADO entre causas (sesión)
    sess_comp = None     # competencia de la sesión abierta
    in_session = 0       # causas hechas en la sesión actual (para reciclar cada N)

    def _scrape_once(causa, d):
        """Una causa. Con sesión: abre/recicla el navegador compartido (cada `session_batch`
        causas o si cambia la competencia) y lo reusa. Sin sesión: navegador propio por causa."""
        nonlocal sess, sess_comp, in_session
        from apps.scraping.service import scrape_and_ingest
        if not use_session:
            return scrape_and_ingest(causa, download_dir=d, embedder=embedder,
                                     headless=headless, ingest=embedder is not None)
        from apps.scraping.registry import open_session
        codigo = causa.competencia.codigo
        if sess is None or sess_comp != codigo or in_session >= session_batch:
            if sess is not None:
                if in_session >= session_batch:
                    _say(f"    ↻ reciclo el navegador (cada {session_batch} causas)")
                sess.close()
            sess = open_session(codigo, headless=headless, max_pdfs=0)
            sess_comp, in_session = codigo, 0
        in_session += 1
        return scrape_and_ingest(causa, download_dir=d, embedder=embedder,
                                 headless=headless, ingest=embedder is not None, session=sess)

    try:
        for due_list in due_by_causa.values():
            if max_causas and count >= max_causas:
                break
            causa = due_list[0].causa
            if causa.status == "processing":
                continue
            res["causas"] += 1
            count += 1

            # ¿algún due necesita datos más frescos que su cadencia? (con force, siempre re-scrapea)
            # Se mide por last_scraped_at (cuándo se REVISÓ, no cuándo cambió) → no re-consulta lo ya visto.
            needs_scrape = force or any(not _within(causa.last_scraped_at, s.update_frequency, now) for s in due_list)
            # Anti-hammer (útil en --loop / --force): si se revisó hace muy poco, no re-scrapear.
            if (needs_scrape and min_refresh_seconds and causa.last_scraped_at
                    and (now - causa.last_scraped_at).total_seconds() < min_refresh_seconds):
                needs_scrape = False
            _say(f"[{count}/{total}] {causa.rit} — {(causa.display_title or '')[:48]}")
            if dry_run:
                _say("    · (dry-run) " + ("toca scrapear" if needs_scrape else "ya fresca"))
                continue

            if needs_scrape and do_scrape:
                t0 = time.monotonic()
                d = os.path.join(str(dj.PDF_STORAGE_ROOT), str(causa.id))
                r = None
                try:
                    r = _scrape_once(causa, d)
                except Exception as exc:  # noqa: BLE001  navegador/PJUD inestable → reciclar + reintentar 1 vez
                    _say(f"    ↻ error ({str(exc).splitlines()[0][:55]}); reintento en navegador nuevo")
                    if sess is not None:
                        sess.close()
                    sess = sess_comp = None
                    in_session = 0
                    try:
                        r = _scrape_once(causa, d)
                    except Exception as exc2:  # noqa: BLE001
                        res["scrape_failed"] += 1
                        _say(f"    ✗ error: {str(exc2).splitlines()[0][:90]}")
                if r is not None:
                    causa.refresh_from_db()
                    dt = time.monotonic() - t0
                    if r.found:
                        res["scraped"] += 1
                        estado = f"{r.nuevos} trámite(s) nuevo(s)" if getattr(r, "nuevos", 0) else "sin cambios"
                        _say(f"    ✓ {estado} · {len(r.historia)} trámites · {dt:.0f}s")
                    else:
                        res["scrape_failed"] += 1
                        _say(f"    ✗ sin datos: {(r.error or 'no encontrada')[:70]} · {dt:.0f}s")
            elif not needs_scrape:
                _say("    · ya estaba fresca (no se re-scrapea)")

            # Cobrar a cada due que quedó servido fresco para SU cadencia.
            for s in due_list:
                if not _within(causa.last_updated_at, s.update_frequency, now):
                    res["not_refreshed"] += 1
                    continue  # no se pudo refrescar para su cadencia → no cobrar, reintenta
                if do_bill:
                    org = get_or_create_primary_org(s.user)
                    try:
                        charge(org, "causa_update", 1, ref=f"causa:{causa.id}",
                               details={"user_id": s.user_id, "freq": s.update_frequency,
                                        "rit": causa.rit})
                    except InsufficientCredit:
                        res["skipped_credit"] += 1
                        continue  # sin saldo → no marcar; reintenta próxima corrida
                s.last_billed_at = now
                s.save(update_fields=["last_billed_at"])
                res["charged"] += 1
    finally:
        if sess is not None:
            sess.close()  # nunca dejar un Chrome abierto al terminar/cortar

    return res
