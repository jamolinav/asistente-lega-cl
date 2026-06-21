from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.decorators.http import require_POST

from . import services
from .forms import EmailAuthenticationForm, RegisterForm

User = get_user_model()


def home(request):
    # El home (marketing) es accesible para todos. Tras iniciar sesión se cae en el dashboard
    # (LOGIN_REDIRECT_URL=dashboard); el usuario logueado puede volver al home desde el nav/logo
    # sin perder el acceso al panel.
    return render(request, "home.html")


def register_view(request):
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = User.objects.create_user(
                email=form.cleaned_data["email"],
                password=form.cleaned_data["password1"],
                full_name=form.cleaned_data["full_name"],
            )
            services.create_personal_organization(user)
            services.record_terms_acceptance(user, request)
            ev = services.create_email_verification(user)
            request.session["pending_verification_user"] = user.pk
            try:
                services.send_verification_email(user, ev.code)
                if not settings.DEBUG:
                    messages.info(request, "Te enviamos un código de verificación a tu correo.")
            except Exception:
                messages.error(request, "No se pudo enviar el correo de verificación; revisa la configuración de email.")
            if settings.DEBUG:
                messages.info(request, f"Código de verificación (modo dev): {ev.code}")
            return redirect("verify_email")
    else:
        form = RegisterForm()
    return render(request, "accounts/register.html", {"form": form})


def verify_email_view(request):
    uid = request.session.get("pending_verification_user")
    user = User.objects.filter(pk=uid).first() if uid else None
    if user is None:
        return redirect("register")
    if request.method == "POST":
        code = (request.POST.get("code") or "").strip()
        if services.verify_email_code(user, code):
            auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            request.session.pop("pending_verification_user", None)
            messages.success(request, "¡Correo verificado! Bienvenido.")
            return redirect("dashboard")
        messages.error(request, "Código inválido o expirado.")
    return render(request, "accounts/verify.html", {"email": user.email})


class EmailLoginView(LoginView):
    template_name = "accounts/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True

    def get_success_url(self):
        return reverse_lazy("dashboard")


@login_required
def logout_view(request):
    auth_logout(request)
    return redirect("home")


@login_required
def dashboard_router(request):
    from apps.causas.models import Causa
    user = request.user
    if user.is_superuser:
        return render(request, "dashboards/superadmin.html", {
            "total_causas": Causa.objects.count(),
            "total_users": User.objects.count(),
        })
    membership = user.memberships.select_related("organization").first()
    ctx = {"membership": membership, "organization": getattr(membership, "organization", None),
           "mis_causas_count": Causa.objects.filter(usuarios=user).count()}
    # Saldo y próximas fechas (para las tarjetas del dashboard).
    try:
        from apps.accounts.services import get_or_create_primary_org
        from apps.billing.services import get_or_create_wallet
        wallet = get_or_create_wallet(get_or_create_primary_org(user))
        ctx["saldo"], ctx["saldo_moneda"] = wallet.balance, wallet.currency
    except Exception:  # noqa: BLE001
        ctx["saldo"] = None
    try:
        from django.utils import timezone
        from apps.causas.models import EventoAgenda
        ctx["proximas_fechas"] = EventoAgenda.objects.filter(
            user=user, activo=True, fecha__gte=timezone.now().date()).count()
    except Exception:  # noqa: BLE001
        ctx["proximas_fechas"] = 0
    if membership and membership.is_manager:
        from apps.accounts.firm import org_member_users
        org = ctx["organization"]
        if org:
            members = org_member_users(org)
            ctx["firm_members_count"] = members.count()
            ctx["firm_causas_count"] = Causa.objects.filter(usuarios__in=members).distinct().count()
        return render(request, "dashboards/admin.html", ctx)
    return render(request, "dashboards/user.html", ctx)


@login_required
def account_profile(request):
    """El usuario actualiza sus datos y su contraseña."""
    user = request.user
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "profile":
            email = (request.POST.get("email") or "").strip().lower()
            if email and email != user.email and \
               User.objects.filter(email=email).exclude(pk=user.pk).exists():
                messages.error(request, "Ese correo ya está en uso por otra cuenta.")
            else:
                user.full_name = (request.POST.get("full_name") or "").strip()
                user.phone = (request.POST.get("phone") or "").strip()
                user.rut = (request.POST.get("rut") or "").strip()
                fields = ["full_name", "phone", "rut"]
                if email and email != user.email:
                    user.email = email
                    fields.append("email")
                user.save(update_fields=fields)
                messages.success(request, "Datos actualizados.")
            return redirect("account_profile")
        if action == "password":
            from django.contrib.auth import update_session_auth_hash
            from django.contrib.auth.password_validation import validate_password
            from django.core.exceptions import ValidationError
            current = request.POST.get("current_password") or ""
            new1 = request.POST.get("new_password1") or ""
            new2 = request.POST.get("new_password2") or ""
            if not user.check_password(current):
                messages.error(request, "Tu contraseña actual no es correcta.")
            elif new1 != new2:
                messages.error(request, "La nueva contraseña y su confirmación no coinciden.")
            else:
                try:
                    validate_password(new1, user)
                    user.set_password(new1)
                    user.save(update_fields=["password"])
                    update_session_auth_hash(request, user)  # no cerrar la sesión
                    messages.success(request, "Contraseña actualizada.")
                except ValidationError as exc:
                    messages.error(request, " ".join(exc.messages))
            return redirect("account_profile")
    return render(request, "accounts/profile.html", {"u": user})


# ── Consola de superadministrador ─────────────────────────────────────────
from django.contrib.auth.decorators import user_passes_test  # noqa: E402
from django.shortcuts import get_object_or_404  # noqa: E402


def _is_superadmin(u):
    return u.is_authenticated and u.is_superuser


@user_passes_test(_is_superadmin)
def console_users(request):
    if request.method == "POST":
        email = (request.POST.get("email") or "").strip().lower()
        password = request.POST.get("password") or ""
        if not email or User.objects.filter(email=email).exists():
            messages.error(request, "Email vacío o ya registrado.")
        elif len(password) < 8:
            messages.error(request, "La clave debe tener al menos 8 caracteres.")
        else:
            u = User.objects.create_user(email=email, password=password,
                                         full_name=request.POST.get("full_name", ""), email_verified=True)
            services.create_personal_organization(u)
            messages.success(request, f"Usuario {email} creado.")
        return redirect("console_users")
    users = User.objects.all().order_by("email").prefetch_related("memberships__organization")
    return render(request, "accounts/console_users.html", {"users": users})


@user_passes_test(_is_superadmin)
def console_user_password(request, pk):
    u = get_object_or_404(User, pk=pk)
    if request.method == "POST":
        pwd = request.POST.get("password") or ""
        if len(pwd) >= 8:
            u.set_password(pwd)
            u.save(update_fields=["password"])
            messages.success(request, f"Clave actualizada para {u.email}.")
            return redirect("console_users")
        messages.error(request, "La clave debe tener al menos 8 caracteres.")
    return render(request, "accounts/console_user_password.html", {"u": u})


@user_passes_test(_is_superadmin)
def console_causas(request):
    from django.db.models import Q
    from apps.causas.models import Causa
    from apps.catalog.models import Tribunal
    from .models import Organization

    user_id = request.GET.get("user") or ""
    q = (request.GET.get("q") or "").strip()
    estado = (request.GET.get("estado") or "").strip()
    tribunal_id = (request.GET.get("tribunal") or "").strip()
    org_id = (request.GET.get("org") or "").strip()

    qs = Causa.objects.select_related("organization", "tribunal").prefetch_related("usuarios").order_by("-id")
    total = Causa.objects.count()
    if user_id:
        qs = qs.filter(usuarios__id=user_id)
    if q:
        qs = qs.filter(Q(caratulado__icontains=q) | Q(rit__icontains=q))
    if estado:
        qs = qs.filter(status=estado)
    if tribunal_id.isdigit():
        qs = qs.filter(tribunal_id=tribunal_id)
    if org_id.isdigit():
        qs = qs.filter(organization_id=org_id)
    causas = list(qs.distinct())
    return render(request, "accounts/console_causas.html", {
        "causas": causas, "total": total, "shown": len(causas),
        "users": User.objects.order_by("email"), "selected": user_id,
        "q": q, "estado": estado, "tribunal": tribunal_id, "org": org_id,
        "status_choices": Causa.Status.choices,
        "tribunales": list(Tribunal.objects.filter(causa__isnull=False).distinct().order_by("nombre").values("id", "nombre")),
        "orgs": list(Organization.objects.order_by("name").values("id", "name")),
        "filtered": bool(user_id or q or estado or tribunal_id or org_id),
    })


@user_passes_test(_is_superadmin)
def console_margin(request):
    """Rentabilidad de la plataforma: lo COBRADO (ingresos) vs el COSTO real de IA, por servicio.
    El costo de IA viene de CreditUsageLog.estimated_cost (tokens×precio del modelo)."""
    from datetime import timedelta
    from decimal import Decimal
    from django.db.models import Sum
    from django.utils import timezone
    from apps.billing.models import CreditUsageLog
    from apps.billing.views import SERVICE_LABELS

    days = request.GET.get("days") or "30"
    days = int(days) if days in ("7", "30", "90") else 30
    since = timezone.now() - timedelta(days=days)
    rows = (CreditUsageLog.objects.filter(created_at__gte=since)
            .values("usage_type")
            .annotate(units=Sum("units"), ingresos=Sum("credits_spent"), costo=Sum("estimated_cost"))
            .order_by("-ingresos"))
    data, tot_ing, tot_cost = [], Decimal("0"), Decimal("0")
    for r in rows:
        ing = r["ingresos"] or Decimal("0")
        cost = r["costo"] or Decimal("0")
        tot_ing += ing
        tot_cost += cost
        data.append({"label": SERVICE_LABELS.get(r["usage_type"], r["usage_type"]),
                     "units": r["units"] or 0, "ingresos": ing, "costo": cost,
                     "margen": ing - cost,
                     "margen_pct": (float((ing - cost) / ing * 100) if ing else None)})
    total = {"ingresos": tot_ing, "costo": tot_cost, "margen": tot_ing - tot_cost,
             "margen_pct": (float((tot_ing - tot_cost) / tot_ing * 100) if tot_ing else None)}
    chart = {"labels": [d["label"] for d in data], "ingresos": [float(d["ingresos"]) for d in data],
             "costo": [float(d["costo"]) for d in data], "has_data": bool(data)}
    return render(request, "accounts/console_margin.html",
                  {"data": data, "total": total, "days": days, "chart": chart})


def _console_back(request):
    """Vuelve a la consola conservando el filtro (next relativo) si viene."""
    nxt = request.POST.get("next") or ""
    return nxt if nxt.startswith("/") else "console_causas"


@user_passes_test(_is_superadmin)
@require_POST
def console_causa_unfollow(request, pk):
    """Desvincula a UN usuario de una causa (la causa sigue para los demás)."""
    from apps.causas.models import Causa
    from apps.causas.follow import leave_causa
    causa = get_object_or_404(Causa, pk=pk)
    user = User.objects.filter(pk=request.POST.get("user_id")).first()
    if user and causa.usuarios.filter(pk=user.pk).exists():
        leave_causa(user, causa)
        messages.success(request, f"{user.email} desvinculado de {causa.rit} (se limpió su agenda y "
                                  "cadencia). La causa sigue para los demás seguidores.")
    else:
        messages.error(request, "No se pudo desvincular (usuario o causa inválidos).")
    return redirect(_console_back(request))


@user_passes_test(_is_superadmin)
@require_POST
def console_causa_delete(request, pk):
    """Elimina la causa DEFINITIVAMENTE (afecta a todos sus seguidores y borra sus datos)."""
    from apps.causas.models import Causa
    causa = get_object_or_404(Causa, pk=pk)
    rit, n = causa.rit, causa.usuarios.count()
    causa.delete()  # cascada: cuadernos, litigantes, RAG, notificaciones; conversaciones → causa NULL
    messages.success(request, f"Causa {rit} eliminada definitivamente (afectaba a {n} usuario(s)).")
    return redirect(_console_back(request))



def resend_verification_view(request):
    uid = request.session.get("pending_verification_user")
    user = User.objects.filter(pk=uid).first() if uid else None
    if user and not user.email_verified:
        ev = services.create_email_verification(user)
        try:
            services.send_verification_email(user, ev.code)
        except Exception:
            messages.error(request, "No se pudo reenviar el correo.")
        if settings.DEBUG:
            messages.info(request, f"Nuevo código (modo dev): {ev.code}")
        else:
            messages.info(request, "Te reenviamos el código a tu correo.")
    return redirect("verify_email")



# ── Páginas legales públicas ───────────────────────────────────────────────
from django.http import Http404  # noqa: E402

LEGAL_SLUGS = {"terminos": "tos", "privacidad": "privacy", "descargo": "disclaimer"}


def legal_doc(request, slug):
    from .models import TermsDocument
    doc_type = LEGAL_SLUGS.get(slug)
    if not doc_type:
        raise Http404("Documento legal no encontrado")
    doc = (TermsDocument.objects.filter(doc_type=doc_type, is_current=True)
           .order_by("-published_at").first())
    return render(request, "legal/document.html", {"doc": doc, "slug": slug})
