from django.db import migrations

# Precios comerciales definitivos (02/12/2026). Ver docs/informe-comercial-luna-ia.md.
#
# Los precios anteriores ($49/$99/$149) dejaban 64%/55%/41% de margen bruto; con 5 h
# de soporte y 3 sedes el plan Clínica perdía dinero. La nueva escalera mantiene el
# margen entre 73% y 78% en los tres planes.
PLANES = {
    "basico": {
        "precio_mensual": "79.00",
        "precio_anual": "790.00",
        "limite_sedes": 1,
        "limite_usuarios": 5,
        "limite_tokens_llm": 2_000_000,
        "limite_almacenamiento_gb": 10,
        "caracteristicas": [
            "1 sede",
            "5 usuarios",
            "10 GB de almacenamiento",
            "Agenda, pacientes, historia clínica, documentos y caja",
            "Agente de WhatsApp con IA",
            "2 millones de tokens de IA al mes",
        ],
        "orden": 1,
    },
    "profesional": {
        "precio_mensual": "179.00",
        "precio_anual": "1790.00",
        "limite_sedes": 2,
        "limite_usuarios": 15,
        "limite_tokens_llm": 10_000_000,
        "limite_almacenamiento_gb": 50,
        "caracteristicas": [
            "2 sedes",
            "15 usuarios",
            "50 GB de almacenamiento",
            "Todos los módulos del ERP",
            "Asistente de IA interno y analítica",
            "10 millones de tokens de IA al mes",
        ],
        "orden": 2,
    },
    "clinica": {
        "precio_mensual": "329.00",
        "precio_anual": "3290.00",
        "limite_sedes": 3,
        "limite_usuarios": 40,
        "limite_tokens_llm": 25_000_000,
        "limite_almacenamiento_gb": 150,
        "caracteristicas": [
            "3 sedes",
            "40 usuarios",
            "150 GB de almacenamiento",
            "Todos los módulos y reportes",
            "Soporte prioritario (8 h)",
            "25 millones de tokens de IA al mes",
        ],
        "orden": 3,
    },
}

# Estado previo (migración 0008): precios de lanzamiento.
ANTERIOR = {
    "basico": {
        "precio_mensual": "49.00",
        "precio_anual": "490.00",
        "caracteristicas": [
            "1 sede",
            "5 usuarios",
            "Agenda, pacientes y caja",
            "Agente de WhatsApp",
            "2 millones de tokens de IA al mes",
        ],
    },
    "profesional": {
        "precio_mensual": "99.00",
        "precio_anual": "990.00",
        "caracteristicas": [
            "2 sedes",
            "15 usuarios",
            "Todos los módulos del ERP",
            "Asistente de IA interno",
            "10 millones de tokens de IA al mes",
        ],
    },
    "clinica": {
        "precio_mensual": "149.00",
        "precio_anual": "1490.00",
        "caracteristicas": [
            "3 sedes",
            "40 usuarios",
            "Todos los módulos y reportes",
            "Soporte prioritario",
            "25 millones de tokens de IA al mes",
        ],
    },
}


def _sincronizar_organizaciones(apps):
    """Copia el límite de tokens del plan a las organizaciones que ya lo tienen."""
    Suscripcion = apps.get_model("suscripciones", "Suscripcion")
    for suscripcion in Suscripcion.objects.select_related("plan").all():
        if not suscripcion.plan_id or not suscripcion.organizacion_id:
            continue
        organizacion = suscripcion.organizacion
        limite = suscripcion.plan.limite_tokens_llm
        if organizacion.limite_tokens_llm_mensual != limite:
            organizacion.limite_tokens_llm_mensual = limite
            organizacion.save(update_fields=["limite_tokens_llm_mensual"])


def actualizar_precios(apps, schema_editor):
    Plan = apps.get_model("suscripciones", "Plan")
    for codigo, datos in PLANES.items():
        Plan.objects.filter(codigo=codigo).update(**datos)
    _sincronizar_organizaciones(apps)


def restaurar_precios(apps, schema_editor):
    Plan = apps.get_model("suscripciones", "Plan")
    for codigo, datos in ANTERIOR.items():
        Plan.objects.filter(codigo=codigo).update(**datos)
    _sincronizar_organizaciones(apps)


class Migration(migrations.Migration):

    dependencies = [
        ("suscripciones", "0008_plan_limite_almacenamiento_gb"),
    ]

    operations = [
        migrations.RunPython(actualizar_precios, restaurar_precios),
    ]
