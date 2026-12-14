from django.core.management.base import BaseCommand

from scheduling.services import generar_bloques_semanales


class Command(BaseCommand):
    help = "Genera los bloques de disponibilidad de las próximas cuatro semanas."

    def handle(self, *args, **options):
        creados = generar_bloques_semanales()
        self.stdout.write(
            self.style.SUCCESS(
                f"Se generaron {creados} bloques de disponibilidad."
            )
        )
