import secrets
from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import authenticate, get_user_model, login as auth_login, logout
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from accounts.models import PasswordResetToken, Usuario
from audit.models import EventoAuditoria
from core.emails import notificar_seguridad_cuenta
from logIn.forms import (
    LoginForm,
    RecuperarPasswordForm,
    RegisterForm,
    RestablecerPasswordForm,
)

User = get_user_model()
MAX_LOGIN_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


def login_view(request):
    if request.GET.get("inactividad"):
        messages.info(
            request,
            "Tu sesión se cerró por inactividad. Vuelve a iniciar sesión para continuar.",
        )

    if request.method == "POST":
        form = LoginForm(request.POST)
        if form.is_valid():
            identifier = form.cleaned_data["email"].strip()
            password = form.cleaned_data["password"]

            user_obj = User.objects.filter(email__iexact=identifier).first()
            if user_obj is None:
                user_obj = User.objects.filter(username__iexact=identifier).first()

            perfil = getattr(user_obj, "perfil_altiro", None) if user_obj else None
            ahora = timezone.now()
            if perfil and perfil.locked_until and perfil.locked_until > ahora:
                form.add_error(
                    None,
                    "Cuenta bloqueada temporalmente por múltiples intentos fallidos. Intenta más tarde.",
                )
                return render(request, "logIn/logIn.html", {"form": form})

            user = (
                authenticate(request, username=user_obj.username, password=password)
                if user_obj
                else None
            )

            if user is not None:
                if not user.is_active or (perfil and not perfil.activo):
                    form.add_error(None, "La cuenta está desactivada.")
                else:
                    if perfil and (perfil.failed_login_attempts or perfil.locked_until):
                        perfil.failed_login_attempts = 0
                        perfil.locked_until = None
                        perfil.save(
                            update_fields=["failed_login_attempts", "locked_until"]
                        )
                    auth_login(request, user)
                    next_url = request.POST.get("next") or request.GET.get("next") or ""
                    if next_url and url_has_allowed_host_and_scheme(
                        next_url, allowed_hosts={request.get_host()}
                    ):
                        return redirect(next_url)
                    return redirect("dashboard")
            else:
                if perfil:
                    perfil.failed_login_attempts += 1
                    campos = ["failed_login_attempts"]
                    if perfil.failed_login_attempts >= MAX_LOGIN_ATTEMPTS:
                        perfil.locked_until = ahora + timedelta(minutes=LOCKOUT_MINUTES)
                        campos.append("locked_until")
                        EventoAuditoria.objects.create(
                            actor=user_obj,
                            accion="login_bloqueado",
                            entidad="Usuario",
                            entidad_id=perfil.pk,
                            datos={"intentos": perfil.failed_login_attempts},
                        )
                        form.add_error(
                            None,
                            f"Demasiados intentos fallidos. Cuenta bloqueada por {LOCKOUT_MINUTES} minutos.",
                        )
                    else:
                        restantes = MAX_LOGIN_ATTEMPTS - perfil.failed_login_attempts
                        form.add_error(
                            None,
                            f"Correo o contraseña incorrectos. Intentos restantes antes de bloqueo: {restantes}.",
                        )
                    perfil.save(update_fields=campos)
                else:
                    form.add_error(None, "Correo o contraseña incorrectos.")
    else:
        form = LoginForm()

    return render(
        request,
        "logIn/logIn.html",
        {"form": form, "next": request.GET.get("next", "")},
    )


def register(request):
    if request.method == "POST":
        form = RegisterForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]
            if (
                User.objects.filter(username__iexact=email).exists()
                or User.objects.filter(email__iexact=email).exists()
            ):
                form.add_error("email", "Ya existe una cuenta registrada con este correo.")
            else:
                comuna_obj = form.cleaned_data["comuna_id"]
                user = User(
                    username=email,
                    email=email,
                    first_name=form.cleaned_data["name"],
                    last_name=form.cleaned_data["lastname"],
                )
                user.set_password(form.cleaned_data["password"])
                user.save()
                # RQ-04: todo registro público crea estrictamente rol CLIENTE
                Usuario.objects.update_or_create(
                    user=user,
                    defaults={
                        "rol": Usuario.Rol.CLIENTE,
                        "telefono": form.cleaned_data["telefono"],
                        "comuna_oficial": comuna_obj,
                        "comuna": comuna_obj.nombre,
                        "activo": True,
                    },
                )
                EventoAuditoria.objects.create(
                    actor=user,
                    accion="registro_cliente",
                    entidad="Usuario",
                    entidad_id=user.pk,
                    datos={"comuna": comuna_obj.nombre},
                )
                messages.success(
                    request,
                    "Cuenta creada correctamente. Ya puedes iniciar sesión como cliente.",
                )
                return redirect("login")
    else:
        form = RegisterForm()

    return render(request, "logIn/register.html", {"form": form})


def recuperar_password(request):
    enviado = False
    if request.method == "POST":
        form = RecuperarPasswordForm(request.POST)
        if form.is_valid():
            email = form.cleaned_data["email"]
            user = User.objects.filter(email__iexact=email, is_active=True).first()
            if user:
                token = secrets.token_urlsafe(32)
                PasswordResetToken.objects.create(
                    user=user,
                    token=token,
                    expires_at=timezone.now() + timedelta(minutes=60),
                )
                enlace = f"/restablecer/{token}/"
                notificar_seguridad_cuenta(
                    user, tipo="recuperacion", enlace=enlace, minutos=60
                )
                EventoAuditoria.objects.create(
                    actor=user,
                    accion="solicitud_recuperacion_password",
                    entidad="User",
                    entidad_id=user.pk,
                    datos={"email": email},
                )
            enviado = True
            messages.info(
                request,
                "Si el correo está registrado, enviamos un enlace de recuperación válido por 60 minutos.",
            )
    else:
        form = RecuperarPasswordForm()

    return render(
        request, "logIn/recuperar.html", {"form": form, "enviado": enviado}
    )


def restablecer_password(request, token):
    token_obj = PasswordResetToken.objects.filter(token=token).select_related("user").first()
    valido = bool(
        token_obj
        and not token_obj.used
        and token_obj.expires_at > timezone.now()
        and token_obj.user.is_active
    )
    if not valido:
        return render(
            request,
            "logIn/restablecer.html",
            {"token_valido": False, "form": None},
            status=400,
        )

    if request.method == "POST":
        form = RestablecerPasswordForm(request.POST, user=token_obj.user)
        if form.is_valid():
            user = token_obj.user
            user.set_password(form.cleaned_data["password"])
            user.save(update_fields=["password"])
            token_obj.used = True
            token_obj.save(update_fields=["used"])
            PasswordResetToken.objects.filter(user=user, used=False).update(used=True)

            perfil = getattr(user, "perfil_altiro", None)
            if perfil and (perfil.failed_login_attempts or perfil.locked_until):
                perfil.failed_login_attempts = 0
                perfil.locked_until = None
                perfil.save(update_fields=["failed_login_attempts", "locked_until"])

            notificar_seguridad_cuenta(user, tipo="cambio", enlace="/login/")
            EventoAuditoria.objects.create(
                actor=user,
                accion="password_restablecida",
                entidad="User",
                entidad_id=user.pk,
                datos={},
            )
            messages.success(
                request, "Tu contraseña se actualizó correctamente. Inicia sesión."
            )
            return redirect("login")
    else:
        form = RestablecerPasswordForm(user=token_obj.user)

    return render(
        request,
        "logIn/restablecer.html",
        {"token_valido": True, "form": form, "token": token},
    )


def logout_view(request):
    logout(request)
    return redirect("home")