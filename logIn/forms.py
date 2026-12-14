import re
from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.validators import RegexValidator

from catalog.models import Comuna

solo_letras_validator = RegexValidator(
    regex=r"^[A-Za-zÁÉÍÓÚáéíóúÄËÏÖÜäëïöüÑñ\s'-]+$",
    message="Solo se permiten letras y espacios (no números ni símbolos).",
)

correo_dominio_validator = RegexValidator(
    regex=r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$",
    message="Ingresa un correo electrónico válido (ej. usuario@dominio.cl).",
)


class LoginForm(forms.Form):
    email = forms.CharField(label="Correo o usuario", max_length=150)
    password = forms.CharField(label="Contraseña", widget=forms.PasswordInput)


class RegisterForm(forms.Form):
    email = forms.EmailField(
        label="Correo electrónico",
        max_length=150,
        validators=[correo_dominio_validator],
    )
    name = forms.CharField(
        label="Nombre",
        max_length=100,
        validators=[solo_letras_validator],
    )
    lastname = forms.CharField(
        label="Apellido",
        max_length=100,
        validators=[solo_letras_validator],
    )
    telefono = forms.CharField(
        label="Teléfono",
        max_length=25,
    )
    comuna_id = forms.ModelChoiceField(
        label="Comuna",
        queryset=Comuna.objects.filter(activa=True).order_by("nombre"),
        empty_label="Selecciona tu comuna",
    )
    password = forms.CharField(
        label="Contraseña",
        min_length=8,
        widget=forms.PasswordInput(),
        error_messages={
            "min_length": "La contraseña debe tener al menos 8 caracteres.",
        },
    )
    confirm_password = forms.CharField(
        label="Confirmar contraseña",
        widget=forms.PasswordInput(),
    )

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip().lower()

    def clean_name(self):
        return " ".join((self.cleaned_data.get("name") or "").strip().split())

    def clean_lastname(self):
        return " ".join((self.cleaned_data.get("lastname") or "").strip().split())

    def clean_telefono(self):
        raw = (self.cleaned_data.get("telefono") or "").strip()
        limpio = re.sub(r"[\s\-()+]", "", raw)
        if limpio.startswith("56") and len(limpio) >= 10:
            limpio = limpio[2:]
        if not limpio.isdigit() or len(limpio) not in (8, 9):
            raise forms.ValidationError(
                "Ingresa un teléfono chileno válido de 8 o 9 dígitos (ej. 912345678)."
            )
        return limpio

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirm_password = cleaned_data.get("confirm_password")
        if password and confirm_password and password != confirm_password:
            self.add_error("confirm_password", "Las contraseñas no coinciden.")
        if password:
            try:
                validate_password(password)
            except forms.ValidationError as exc:
                for err in exc.messages:
                    self.add_error("password", err)
        return cleaned_data


class RecuperarPasswordForm(forms.Form):
    email = forms.EmailField(
        label="Correo electrónico registrado",
        max_length=150,
        validators=[correo_dominio_validator],
    )

    def clean_email(self):
        return (self.cleaned_data.get("email") or "").strip().lower()


class RestablecerPasswordForm(forms.Form):
    password = forms.CharField(
        label="Nueva contraseña",
        min_length=8,
        widget=forms.PasswordInput(),
    )
    confirm_password = forms.CharField(
        label="Confirmar nueva contraseña",
        widget=forms.PasswordInput(),
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        password = cleaned_data.get("password")
        confirm_password = cleaned_data.get("confirm_password")
        if password and confirm_password and password != confirm_password:
            self.add_error("confirm_password", "Las contraseñas no coinciden.")
        if password:
            try:
                validate_password(password, user=self.user)
            except forms.ValidationError as exc:
                for err in exc.messages:
                    self.add_error("password", err)
        return cleaned_data