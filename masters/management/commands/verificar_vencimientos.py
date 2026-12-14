from django.core.management.base import BaseCommand

from core.middleware import cerrar_solicitudes_vencidas, verificar_documentos_por_vencer


class Command(BaseCommand):
    help = "Verifica licencias/antecedentes por vencer o vencidos (RQ-08) y cierra solicitudes vencidas (RQ-18)."

    def handle(self, *args, **options):
        alertas = verificar_documentos_por_vencer()
        solicitudes = cerrar_solicitudes_vencidas()
        self.stdout.write(
            self.style.SUCCESS(
                f"Verificación completada: {alertas} alertas de documentos y {solicitudes} solicitudes cerradas."
            )
        )
