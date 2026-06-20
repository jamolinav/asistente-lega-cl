from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import AuthenticationForm
from django.core.exceptions import ValidationError
from django.utils.safestring import mark_safe

User = get_user_model()

INPUT_CLS = (
    "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-slate-900 "
    "placeholder-slate-400 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-200 outline-none"
)


def _style(fields):
    for f in fields.values():
        if isinstance(f.widget, (forms.CheckboxInput,)):
            continue
        f.widget.attrs.setdefault("class", INPUT_CLS)


class EmailAuthenticationForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Correo electrónico"
        self.fields["username"].widget = forms.EmailInput(
            attrs={"autofocus": True, "class": INPUT_CLS, "placeholder": "tu@correo.cl"}
        )
        self.fields["password"].widget = forms.PasswordInput(
            attrs={"class": INPUT_CLS, "placeholder": "••••••••"}
        )

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.email_verified and not (user.is_staff or user.is_superuser):
            raise ValidationError(
                "Debes verificar tu correo antes de ingresar.", code="unverified"
            )


class RegisterForm(forms.Form):
    full_name = forms.CharField(label="Nombre completo", max_length=255)
    email = forms.EmailField(label="Correo electrónico")
    password1 = forms.CharField(label="Contraseña", widget=forms.PasswordInput, min_length=8)
    password2 = forms.CharField(label="Repite la contraseña", widget=forms.PasswordInput)
    accept_terms = forms.BooleanField(label=mark_safe(
        'Acepto los <a href="/legal/terminos/" target="_blank" class="text-indigo-600 underline">Términos</a>, '
        'la <a href="/legal/privacidad/" target="_blank" class="text-indigo-600 underline">Política de Privacidad</a> '
        'y el <a href="/legal/descargo/" target="_blank" class="text-indigo-600 underline">Descargo</a>.'))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _style(self.fields)

    def clean_email(self):
        email = self.cleaned_data["email"].lower()
        if User.objects.filter(email=email).exists():
            raise ValidationError("Ya existe una cuenta con este correo.")
        return email

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "Las contraseñas no coinciden.")
        return cleaned
