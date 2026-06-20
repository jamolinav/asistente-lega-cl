"""Servicios del panel de estudio jurídico (rol admin de una Organization).

Gestión de miembros (invitar/rol/quitar), causas compartidas (en el modelo global,
"compartir" = agregar a un miembro como seguidor de la causa) y config LLM por org.
No requiere modelos nuevos.
"""
from __future__ import annotations

import secrets

from django.contrib.auth import get_user_model

from .models import Membership, Organization


def manager_org(user):
    """Organización que el usuario administra (owner/admin), o None."""
    m = (user.memberships.select_related("organization")
         .filter(role__in=[Membership.Role.OWNER, Membership.Role.ADMIN]).first())
    return m.organization if m else None


def org_members(org):
    return (Membership.objects.filter(organization=org)
            .select_related("user").order_by("role", "user__email"))


def org_member_users(org):
    User = get_user_model()
    return User.objects.filter(memberships__organization=org).distinct()


def invite_member(org, email, *, role=Membership.Role.MEMBER, inviter=None):
    """Agrega un miembro por email. Si el usuario no existe, lo crea con clave temporal.

    Devuelve (membership, created_user: bool, temp_password|None). Al sumar el 2º
    miembro, marca la organización como estudio (firm).
    """
    User = get_user_model()
    email = (email or "").strip().lower()
    if not email:
        raise ValueError("Email vacío")
    user = User.objects.filter(email=email).first()
    temp_pw = None
    created = False
    if user is None:
        temp_pw = secrets.token_urlsafe(9)
        user = User.objects.create_user(email=email, password=temp_pw, email_verified=True)
        created = True
    membership, _ = Membership.objects.get_or_create(
        user=user, organization=org, defaults={"role": role})
    if membership.role != role:
        membership.role = role
        membership.save(update_fields=["role"])
    # al pasar de 1 a 2+ miembros, es un estudio
    if org.type != Organization.Type.FIRM and Membership.objects.filter(organization=org).count() > 1:
        org.type = Organization.Type.FIRM
        org.save(update_fields=["type"])
    try:
        _send_invite_email(org, user, inviter, temp_pw)
    except Exception:  # noqa: BLE001
        pass
    return membership, created, temp_pw


def set_member_role(org, user_id, role):
    m = Membership.objects.filter(organization=org, user_id=user_id).first()
    if not m:
        return None
    # no degradar al último owner
    if m.role == Membership.Role.OWNER and role != Membership.Role.OWNER:
        owners = Membership.objects.filter(organization=org, role=Membership.Role.OWNER).count()
        if owners <= 1:
            raise ValueError("No puedes quitar al único dueño del estudio.")
    m.role = role
    m.save(update_fields=["role"])
    return m


def remove_member(org, user_id):
    m = Membership.objects.filter(organization=org, user_id=user_id).first()
    if not m:
        return False
    if m.role == Membership.Role.OWNER and \
       Membership.objects.filter(organization=org, role=Membership.Role.OWNER).count() <= 1:
        raise ValueError("No puedes quitar al único dueño del estudio.")
    m.delete()
    return True


def _send_invite_email(org, user, inviter, temp_pw):
    from django.conf import settings
    from django.core.mail import send_mail
    quien = getattr(inviter, "email", "") or "un administrador"
    cuerpo = [f"Hola,", "", f"{quien} te agregó al estudio «{org.name}» en asistente·legal."]
    if temp_pw:
        cuerpo += ["", f"Tu clave temporal es: {temp_pw}", "Ingresa y cámbiala en tu primer acceso."]
    else:
        cuerpo += ["", "Ya tienes cuenta: ingresa con tu correo y verás las causas del estudio."]
    cuerpo += ["", "— asistente·legal"]
    send_mail(f"Te sumaron al estudio {org.name}", "\n".join(cuerpo),
              getattr(settings, "DEFAULT_FROM_EMAIL", None), [user.email], fail_silently=True)
