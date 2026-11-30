from datetime import timedelta

from django.conf import settings
from django.db import migrations
from django.utils import timezone

PLANES = [
    {
        "codigo": "basico",
        "nombre": "Básico",
        "descripcion": "Para consultorios de una sede",
        "precio_mensual": "49.00",
        "precio_anual": "490.00",
        "limite_sedes": 1,
        "limite_usuarios": 5,
        "limite_tokens_llm": 500_000,
        "caracteristicas": [
            "1 sede",
            "5 usuarios",
            "Agenda, pacientes y caja",
            "Agente de WhatsApp",
            "500 mil tokens de IA al mes",
        ],
        "orden": 1,
    },
    {
        "codigo": "profesional",
        "nombre": "Profesional",
        "descripcion": "Para clínicas con dos sedes",
        "precio_mensual": "99.00",
        "precio_anual": "990.00",
        "limite_sedes": 2,
        "limite_usuarios": 15,
        "limite_tokens_llm": 2_000_000,
        "caracteristicas": [
            "2 sedes",
            "15 usuarios",
            "Todos los módulos del ERP",
            "Asistente de IA interno",
            "2 millones de tokens de IA al mes",
        ],
        "orden": 2,
    },
    {
        "codigo": "clinica",
        "nombre": "Clínica",
        "descripcion": "Para clínicas con tres sedes o más",
        "precio_mensual": "149.00",
        "precio_anual": "1490.00",
        "limite_sedes": 3,
        "limite_usuarios": 40,
        "limite_tokens_llm": 5_000_000,
        "caracteristicas": [
            "3 sedes",
            "40 usuarios",
            "Todos los módulos y reportes",
            "Soporte prioritario",
            "5 millones de tokens de IA al mes",
        ],
        "orden": 3,
    },
]


def sembrar(apps, schema_editor):
    Plan = apps.get_model("suscripciones", "Plan")
    Suscripcion = apps.get_model("suscripciones", "Suscripcion")
    Organizacion = apps.get_model("sedes", "Organizacion")

    for datos in PLANES:
        codigo = datos["codigo"]
        Plan.objects.update_or_create(
            codigo=codigo, defaults={**datos, "moneda": "USD", "activo": True}
        )

    hoy = timezone.localdate()
    dias = getattr(settings, "SUSCRIPCION_DIAS_PRUEBA", 14)
    for organizacion in Organizacion.objects.all():
        Suscripcion.objects.get_or_create(
            organizacion=organizacion,
            defaults={
                "estado": "prueba",
                "prueba_hasta": hoy + timedelta(days=dias),
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("suscripciones", "0001_initial"),
        ("sedes", "0001_initial"),
    ]

    operations = [migrations.RunPython(sembrar, migrations.RunPython.noop)]
