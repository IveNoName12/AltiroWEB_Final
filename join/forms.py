import re
from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone

from catalog.models import Comuna, Servicio
from masters.models import PerfilMaestro
from masters.utils import (
    normalizar_pasaporte,
    normalizar_rut,
    texto_requiere_sec,
    validar_archivo_seguro,
    validar_pasaporte,
    validar_rut,
)

LETRAS_REGEX = re.compile(r"^[a-zA-ZáéíóúÁÉÍÓÚäëïöüÄËÏÖÜñÑ,\s'-]+$")
DIRECCION_REGEX = re.compile(r"^[a-zA-Z0-9áéíóúÁÉÍÓÚäëïöüÄËÏÖÜñÑ.,\s#-]+$")


class PostulacionMaestroForm(forms.Form):
    nombre = forms.CharField(max_length=100)
    apellido = forms.CharField(max_length=100)
    tipo_documento = forms.ChoiceField(
        choices=[("rut", "RUT chileno"), ("pasaporte", "Pasaporte")],
        initial="rut",
        required=False,
    )
    rut = forms.CharField(max_length=12)
    telefono = forms.CharField(max_length=12)
    correo = forms.EmailField(max_length=150)
    especialidad = forms.CharField(max_length=150)
    servicios = forms.ModelMultipleChoiceField(
        queryset=Servicio.objects.filter(activo=True).order_by("nombre"),
        required=True,
        error_messages={"required": "Selecciona al menos un servicio del catálogo."},
    )
    comunas = forms.ModelMultipleChoiceField(
        queryset=Comuna.objects.filter(activa=True).order_by("nombre"),
        required=True,
        error_messages={"required": "Selecciona al menos una comuna de cobertura."},
    )
    tarifa_base = forms.DecimalField(
        max_digits=10,
        decimal_places=0,
        min_value=1000,
        initial=25000,
    )
    descripcion = forms.CharField(required=False, widget=forms.Textarea)
    direccion = forms.CharField(max_length=200)
    foto_carne = forms.FileField(required=False)
    certificado_antecedentes = forms.FileField(required=False)
    antecedentes_vence_el = forms.DateField(required=True)
    sec_clase = forms.CharField(max_length=30, required=False)
    sec_numero = forms.CharField(max_length=80, required=False)
    sec_vence_el = forms.DateField(required=False)
    archivo_sec = forms.FileField(required=False)

    def __init__(self, *args, perfil_existente=None, **kwargs):
        self.perfil_existente = perfil_existente
        super().__init__(*args, **kwargs)

    def _validar_alfabetico(self, valor, etiqueta):
        limpio = " ".join((valor or "").strip().split())
        if not limpio:
            raise forms.ValidationError(
                f"{etiqueta} no puede estar vacío ni contener solo espacios."
            )
        if not LETRAS_REGEX.match(limpio):
            raise forms.ValidationError(
                f"{etiqueta} solo puede contener letras y espacios."
            )
        return limpio

    def clean_nombre(self):
        return self._validar_alfabetico(self.cleaned_data.get("nombre"), "El nombre")

    def clean_apellido(self):
        return self._validar_alfabetico(
            self.cleaned_data.get("apellido"), "El apellido"
        )

    def clean_especialidad(self):
        return self._validar_alfabetico(
            self.cleaned_data.get("especialidad"), "La especialidad"
        )

    def clean_tipo_documento(self):
        tipo = (self.cleaned_data.get("tipo_documento") or "rut").strip().lower()
        return tipo if tipo in ("rut", "pasaporte") else "rut"

    def clean_rut(self):
        raw = self.cleaned_data.get("rut") or ""
        tipo = (
            self.cleaned_data.get("tipo_documento")
            or (self.data.get("tipo_documento") if hasattr(self, "data") else None)
            or "rut"
        ).strip().lower()

        if tipo == "pasaporte":
            if not validar_pasaporte(raw):
                raise forms.ValidationError(
                    "Ingresa un número de pasaporte válido (6 a 12 caracteres alfanuméricos)."
                )
            norm = normalizar_pasaporte(raw)
            qs = PerfilMaestro.objects.filter(rut=norm)
            if self.perfil_existente:
                qs = qs.exclude(pk=self.perfil_existente.pk)
            if qs.exists():
                raise forms.ValidationError(
                    "Ya existe otra postulación o maestro registrado con este pasaporte."
                )
            return norm

        if not validar_rut(raw):
            raise forms.ValidationError(
                "El RUT ingresado no es válido (dígito verificador incorrecto)."
            )
        norm = normalizar_rut(raw)
        qs = PerfilMaestro.objects.filter(rut=norm)
        if self.perfil_existente:
            qs = qs.exclude(pk=self.perfil_existente.pk)
        if qs.exists():
            raise forms.ValidationError(
                "Ya existe otra postulación o maestro registrado con este RUT."
            )
        return norm

    def clean_direccion(self):
        limpio = " ".join((self.cleaned_data.get("direccion") or "").strip().split())
        if not limpio or not DIRECCION_REGEX.match(limpio):
            raise forms.ValidationError("Ingresa una dirección válida.")
        if not re.search(r"[a-zA-ZáéíóúÁÉÍÓÚñÑ]", limpio) or not re.search(
            r"\d", limpio
        ):
            raise forms.ValidationError(
                "La dirección debe incluir calle y numeración (ej. Av. Principal 123)."
            )
        return limpio

    def clean_telefono(self):
        raw = (self.cleaned_data.get("telefono") or "").strip()
        limpio = re.sub(r"[\s\-()+]", "", raw)
        if limpio.startswith("56") and len(limpio) >= 10:
            limpio = limpio[2:]
        if not limpio.isdigit() or len(limpio) not in (8, 9):
            raise forms.ValidationError(
                "Ingresa un teléfono válido de 8 o 9 dígitos (ej. 912345678)."
            )
        return limpio

    def clean_correo(self):
        correo = (self.cleaned_data.get("correo") or "").strip().lower()
        if "@" not in correo:
            raise forms.ValidationError("Ingresa un correo electrónico válido.")
        dominio = correo.split("@")[-1]
        if "." not in dominio or dominio.startswith(".") or dominio.endswith("."):
            raise forms.ValidationError(
                "El correo debe incluir un dominio válido (ej. usuario@dominio.cl)."
            )
        return correo

    def clean_antecedentes_vence_el(self):
        fecha = self.cleaned_data.get("antecedentes_vence_el")
        if fecha and fecha < timezone.localdate():
            raise forms.ValidationError(
                "El certificado de antecedentes no puede estar vencido."
            )
        return fecha

    def clean_foto_carne(self):
        archivo = self.cleaned_data.get("foto_carne")
        if not archivo:
            if self.perfil_existente and self.perfil_existente.foto_carnet:
                return None
            raise forms.ValidationError("Debes subir una foto de carné (.jpg o .png).")
        try:
            return validar_archivo_seguro(archivo, permitir_pdf=False)
        except ValidationError as exc:
            raise forms.ValidationError(exc.messages)

    def clean_certificado_antecedentes(self):
        archivo = self.cleaned_data.get("certificado_antecedentes")
        if not archivo:
            if (
                self.perfil_existente
                and self.perfil_existente.certificado_antecedentes
            ):
                return None
            raise forms.ValidationError(
                "Debes subir el certificado de antecedentes (PDF, JPG o PNG)."
            )
        try:
            return validar_archivo_seguro(archivo, permitir_pdf=True)
        except ValidationError as exc:
            raise forms.ValidationError(exc.messages)

    def clean_archivo_sec(self):
        archivo = self.cleaned_data.get("archivo_sec")
        if not archivo:
            return None
        try:
            return validar_archivo_seguro(archivo, permitir_pdf=True)
        except ValidationError as exc:
            raise forms.ValidationError(exc.messages)

    def clean(self):
        cleaned = super().clean()
        especialidad = cleaned.get("especialidad") or ""
        servicios = cleaned.get("servicios") or []
        requiere_sec = texto_requiere_sec(especialidad) or any(
            s.requiere_sec or texto_requiere_sec(s.nombre) for s in servicios
        )
        if requiere_sec:
            sec_numero = (cleaned.get("sec_numero") or "").strip()
            sec_vence = cleaned.get("sec_vence_el")
            archivo_sec = cleaned.get("archivo_sec")
            tiene_sec_previa = bool(
                self.perfil_existente
                and self.perfil_existente.licencias.filter(tipo="sec").exists()
            )
            if not sec_numero:
                self.add_error(
                    "sec_numero",
                    "Los oficios de gas o electricidad requieren número de licencia SEC.",
                )
            if not sec_vence:
                self.add_error(
                    "sec_vence_el",
                    "Debes indicar la fecha de vencimiento de tu licencia SEC.",
                )
            elif sec_vence < timezone.localdate():
                self.add_error(
                    "sec_vence_el",
                    "La licencia SEC debe estar vigente (fecha futura o actual).",
                )
            if not archivo_sec and not tiene_sec_previa:
                self.add_error(
                    "archivo_sec",
                    "Debes adjuntar tu certificado o credencial de licencia SEC.",
                )
        return cleaned