"""Seguir una causa = añadir al usuario como seguidor + crear su preferencia de cadencia.

Centraliza el alta de seguidores para que TODO seguidor tenga su `CausaUserSettings`
(frecuencia de actualización/cobro). Lo usan agregar_causa, la importación masiva y
cualquier otro punto que haga seguir una causa.
"""
from __future__ import annotations


def follow_causa(user, causa, *, frequency: str | None = None):
    """Hace que `user` siga `causa`. Devuelve su CausaUserSettings.

    Si ya seguía, respeta su frecuencia salvo que se pase una nueva explícita.
    """
    from apps.notifications.models import CausaUserSettings

    causa.usuarios.add(user)
    settings_obj, created = CausaUserSettings.objects.get_or_create(
        user=user, causa=causa,
        defaults={"update_frequency": frequency or CausaUserSettings.Frequency.WEEKLY},
    )
    if frequency and not created and settings_obj.update_frequency != frequency:
        settings_obj.update_frequency = frequency
        settings_obj.save(update_fields=["update_frequency"])
    return settings_obj


def leave_causa(user, causa) -> None:
    """Deja de seguir: quita al usuario de la causa y limpia SUS dependencias por-usuario.

    Limpia: preferencias de cadencia (`CausaUserSettings`, corta cobros futuros) y los
    eventos de agenda de esa causa (`EventoAgenda`, evita avisos/cobros de algo que ya no
    sigue). NO toca lo compartido ni lo histórico: la causa y sus datos siguen para los
    demás seguidores; las conversaciones del usuario se conservan (son suyas, no se borran);
    los cobros ya realizados quedan en el historial. Centraliza el "dejar de seguir" para
    que web y consola limpien lo mismo.
    """
    from apps.notifications.models import CausaUserSettings
    from apps.causas.models import EventoAgenda

    causa.usuarios.remove(user)
    CausaUserSettings.objects.filter(user=user, causa=causa).delete()
    EventoAgenda.objects.filter(user=user, causa=causa).delete()
