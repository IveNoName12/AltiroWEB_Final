from django import forms
from django.utils import timezone

from scheduling.models import DisponibilidadSemanal


class DisponibilidadSemanalForm(forms.ModelForm):
    class Meta:
        model = DisponibilidadSemanal
        fields = ("dia_semana", "hora_inicio", "hora_fin", "activa")
        widgets = {
            "hora_inicio": forms.TimeInput(attrs={"type": "time"}),
            "hora_fin": forms.TimeInput(attrs={"type": "time"}),
        }


class DisponibilidadForm(forms.Form):
    inicio = forms.DateTimeField(
        label="Desde",
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )
    fin = forms.DateTimeField(
        label="Hasta",
        input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(
            format="%Y-%m-%dT%H:%M",
            attrs={"type": "datetime-local"},
        ),
    )

    def clean(self):
        cleaned_data = super().clean()
        inicio = cleaned_data.get("inicio")
        fin = cleaned_data.get("fin")
        if inicio and fin:
            if fin <= inicio:
                self.add_error("fin", "La hora de término debe ser posterior al inicio.")
            if inicio <= timezone.now():
                self.add_error("inicio", "La disponibilidad debe ser futura.")
        return cleaned_data
