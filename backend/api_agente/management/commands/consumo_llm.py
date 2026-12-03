from django.core.management.base import BaseCommand, CommandError
from django.db.models import Sum

from api_agente.consumo import (
    limite_tokens_periodo,
    periodo_consumo,
    tokens_usados_periodo,
)
from api_agente.models import ConsumoLLM
from sedes.models import Organizacion


class Command(BaseCommand):
    help = (
        "Muestra el consumo de tokens de IA del periodo de suscripción por "
        "organización. También permite fijar el límite del periodo o "
        "bloquear/desbloquear el servicio."
    )

    def add_arguments(self, parser):
        parser.add_argument("--organizacion", type=int, help="Id de la organización")
        parser.add_argument(
            "--limite", type=int, help="Tokens incluidos por periodo (0 = sin límite)"
        )
        parser.add_argument("--bloquear", action="store_true", help="Bloquea nuevas llamadas al LLM")
        parser.add_argument("--desbloquear", action="store_true", help="Vuelve a permitir llamadas")

    def handle(self, *args, **options):
        organizaciones = Organizacion.objects.all().order_by("nombre")
        if options["organizacion"]:
            organizaciones = organizaciones.filter(pk=options["organizacion"])
            if not organizaciones.exists():
                raise CommandError("La organización indicada no existe.")

        if not organizaciones.exists():
            self.stdout.write(self.style.WARNING("No hay organizaciones registradas."))
            return

        for organizacion in organizaciones:
            cambios = []
            if options["limite"] is not None:
                organizacion.limite_tokens_llm_mensual = max(0, options["limite"])
                cambios.append("limite_tokens_llm_mensual")
            if options["bloquear"]:
                organizacion.consumo_llm_bloqueado = True
                cambios.append("consumo_llm_bloqueado")
            if options["desbloquear"]:
                organizacion.consumo_llm_bloqueado = False
                cambios.append("consumo_llm_bloqueado")
            if cambios:
                organizacion.save(update_fields=cambios)

            usado = tokens_usados_periodo(organizacion)
            inicio, fin = periodo_consumo(organizacion)
            limite = limite_tokens_periodo(organizacion)
            costo = (
                ConsumoLLM.objects.filter(
                    organizacion=organizacion, creado__gte=inicio
                ).aggregate(total=Sum("costo_estimado"))["total"]
                or 0
            )
            estado = "bloqueado" if organizacion.consumo_llm_bloqueado else "activo"
            periodo = inicio.date().isoformat() + (
                f" → {fin.isoformat()}" if fin else ""
            )
            self.stdout.write(
                f"{organizacion.nombre}: {usado} tokens usados"
                + (f" de {limite}" if limite else " (sin límite)")
                + f", costo estimado {costo}, estado {estado}, periodo {periodo}"
            )
