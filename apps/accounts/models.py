"""Cuentas: usuario (login por email), organizaciones, equipos, roles y términos.

Roles:
- superadmin de plataforma  → User.is_superuser (Django)
- admin / user de un estudio → Membership.role dentro de una Organization
"""
from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra):
        if not email:
            raise ValueError("El email es obligatorio")
        email = self.normalize_email(email)
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("email_verified", True)
        if extra.get("is_staff") is not True:
            raise ValueError("El superusuario debe tener is_staff=True")
        if extra.get("is_superuser") is not True:
            raise ValueError("El superusuario debe tener is_superuser=True")
        return self._create_user(email, password, **extra)


class User(AbstractUser):
    username = None  # el email reemplaza al username
    email = models.EmailField("correo electrónico", unique=True)
    full_name = models.CharField("nombre completo", max_length=255, blank=True)
    phone = models.CharField("teléfono", max_length=30, blank=True)
    # Opcional. Si se ingresa, permite identificar automáticamente si el usuario es parte
    # (demandante/demandado) en sus causas y personalizar las recomendaciones de la IA.
    rut = models.CharField("RUT", max_length=15, blank=True, help_text="Opcional, para identificarte como litigante.")
    email_verified = models.BooleanField("email verificado", default=False)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []

    objects = UserManager()

    class Meta:
        verbose_name = "usuario"
        verbose_name_plural = "usuarios"

    def __str__(self) -> str:
        return self.email

    @property
    def primary_membership(self):
        return self.memberships.select_related("organization").first()


class Organization(models.Model):
    """Tenant. Puede ser una persona/abogado independiente o un estudio jurídico."""

    class Type(models.TextChoices):
        INDIVIDUAL = "individual", "Persona / Abogado independiente"
        FIRM = "firm", "Estudio jurídico"

    name = models.CharField("nombre", max_length=200)
    type = models.CharField(max_length=20, choices=Type.choices, default=Type.INDIVIDUAL)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name="organizations_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "organización"
        verbose_name_plural = "organizaciones"

    def __str__(self) -> str:
        return f"{self.name} ({self.get_type_display()})"


class Membership(models.Model):
    """Relación usuario ↔ organización, con rol dentro del tenant."""

    class Role(models.TextChoices):
        OWNER = "owner", "Dueño"
        ADMIN = "admin", "Administrador"
        MEMBER = "member", "Miembro"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="memberships")
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.MEMBER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "organization")]
        verbose_name = "membresía"
        verbose_name_plural = "membresías"

    def __str__(self) -> str:
        return f"{self.user} @ {self.organization} ({self.get_role_display()})"

    @property
    def is_manager(self) -> bool:
        return self.role in (self.Role.OWNER, self.Role.ADMIN)


class Team(models.Model):
    """Grupo de usuarios dentro de una organización (para estudios)."""

    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="teams")
    name = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("organization", "name")]
        verbose_name = "equipo"
        verbose_name_plural = "equipos"

    def __str__(self) -> str:
        return f"{self.name} — {self.organization}"


class TeamMembership(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name="memberships")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="team_memberships")

    class Meta:
        unique_together = [("team", "user")]

    def __str__(self) -> str:
        return f"{self.user} ∈ {self.team}"


class EmailVerification(models.Model):
    """Código de verificación de correo (emails reales obligatorios)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="email_verifications")
    code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)

    def is_valid(self) -> bool:
        return self.used_at is None and timezone.now() < self.expires_at

    def __str__(self) -> str:
        return f"Verif {self.user} ({'usado' if self.used_at else 'pendiente'})"


class TermsDocument(models.Model):
    """Documento legal versionado (Términos, Privacidad, Descargo)."""

    class DocType(models.TextChoices):
        TOS = "tos", "Términos de Servicio"
        PRIVACY = "privacy", "Política de Privacidad"
        DISCLAIMER = "disclaimer", "Descargo de responsabilidad"

    doc_type = models.CharField(max_length=20, choices=DocType.choices)
    version = models.CharField(max_length=20)
    title = models.CharField(max_length=200)
    body = models.TextField()
    is_current = models.BooleanField(default=True)
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("doc_type", "version")]
        verbose_name = "documento legal"
        verbose_name_plural = "documentos legales"

    def __str__(self) -> str:
        return f"{self.get_doc_type_display()} v{self.version}"


class TermsAcceptance(models.Model):
    """Registro de aceptación de un documento legal por un usuario (trazabilidad)."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="terms_acceptances")
    document = models.ForeignKey(TermsDocument, on_delete=models.CASCADE, related_name="acceptances")
    accepted_at = models.DateTimeField(auto_now_add=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=400, blank=True)

    class Meta:
        unique_together = [("user", "document")]
        verbose_name = "aceptación de términos"
        verbose_name_plural = "aceptaciones de términos"

    def __str__(self) -> str:
        return f"{self.user} aceptó {self.document}"
