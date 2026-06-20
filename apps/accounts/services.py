"""Lógica de cuentas: organización personal, verificación de email, aceptación de términos."""
import random
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import (
    Organization, Membership, EmailVerification, TermsDocument, TermsAcceptance,
)

VERIFICATION_TTL_MINUTES = 30


def get_client_ip(request):
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff:
        return xff.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


@transaction.atomic
def create_personal_organization(user):
    """Crea la organización personal del usuario y lo deja como OWNER."""
    org = Organization.objects.create(
        name=(user.full_name or user.email).strip(),
        type=Organization.Type.INDIVIDUAL,
        created_by=user,
    )
    Membership.objects.create(user=user, organization=org, role=Membership.Role.OWNER)
    try:
        from apps.billing.services import apply_welcome_credit
        apply_welcome_credit(org)
    except Exception:
        pass  # billing best-effort; no bloquear el registro
    return org


def create_email_verification(user):
    code = f"{random.randint(0, 999999):06d}"
    return EmailVerification.objects.create(
        user=user,
        code=code,
        expires_at=timezone.now() + timedelta(minutes=VERIFICATION_TTL_MINUTES),
    )


def verify_email_code(user, code) -> bool:
    ev = user.email_verifications.filter(used_at__isnull=True).order_by("-created_at").first()
    if ev is None or not ev.is_valid() or ev.code != str(code).strip():
        return False
    ev.used_at = timezone.now()
    ev.save(update_fields=["used_at"])
    user.email_verified = True
    user.save(update_fields=["email_verified"])
    return True


def record_terms_acceptance(user, request):
    """Registra la aceptación de todos los documentos legales vigentes."""
    ip = get_client_ip(request)
    ua = (request.META.get("HTTP_USER_AGENT") or "")[:400]
    for doc in TermsDocument.objects.filter(is_current=True):
        TermsAcceptance.objects.get_or_create(
            user=user, document=doc, defaults={"ip": ip, "user_agent": ua},
        )


def get_or_create_primary_org(user):
    """Org principal del usuario; si no tiene ninguna, le crea una personal."""
    m = user.memberships.select_related("organization").first()
    if m:
        return m.organization
    return create_personal_organization(user)


def send_verification_email(user, code):
    """Envía el código de verificación (HTML con marca + texto plano de respaldo)."""
    from django.conf import settings
    from django.core.mail import EmailMultiAlternatives
    from django.template.loader import render_to_string

    nombre = f" {user.full_name}" if user.full_name else ""
    subject = "Tu código de verificación — asistente·legal"
    text_body = (
        f"Hola{nombre},\n\n"
        f"Tu código de verificación es: {code}\n\n"
        f"Ingrésalo en la aplicación para activar tu cuenta. Vence en 30 minutos.\n\n"
        f"Si no creaste esta cuenta, puedes ignorar este correo.\n\n— asistente·legal"
    )
    html_body = render_to_string("emails/verification.html", {"code": code, "nombre": nombre})
    msg = EmailMultiAlternatives(subject, text_body, settings.DEFAULT_FROM_EMAIL, [user.email])
    msg.attach_alternative(html_body, "text/html")
    msg.send()
