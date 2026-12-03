from django.db import migrations

# Posicionamiento de precio «competir en valor» → «competir en precio» (02/12/2026).
#
# El estudio de mercado (docs/informe-comercial-luna-ia.md §5.14) mostró que la
# competencia local en Honduras cobra $24–$146/mes para el mismo rango de sedes
# (Molaris, CloudDent 360, DentalSoft HN). Los $329 del plan Clínica quedaban
# 2,3–4,5× por encima, así que se adopta la escalera $59 / $119 / $219.
#
# Los límites (sedes, usuarios, tokens, almacenamiento) y los módulos no cambian.
PLANES = {
    "basico": {"precio_mensual": "59.00", "precio_anual": "590.00"},
    "profesional": {"precio_mensual": "119.00", "precio_anual": "1190.00"},
    "clinica": {"precio_mensual": "219.00", "precio_anual": "2190.00"},
}

# Escalera anterior (migración 0009).
ANTERIOR = {
    "basico": {"precio_mensual": "79.00", "precio_anual": "790.00"},
    "profesional": {"precio_mensual": "179.00", "precio_anual": "1790.00"},
    "clinica": {"precio_mensual": "329.00", "precio_anual": "3290.00"},
}


def actualizar(apps, schema_editor):
    Plan = apps.get_model("suscripciones", "Plan")
    for codigo, datos in PLANES.items():
        Plan.objects.filter(codigo=codigo).update(**datos)


def restaurar(apps, schema_editor):
    Plan = apps.get_model("suscripciones", "Plan")
    for codigo, datos in ANTERIOR.items():
        Plan.objects.filter(codigo=codigo).update(**datos)


class Migration(migrations.Migration):

    dependencies = [
        ("suscripciones", "0009_actualizar_precios_planes"),
    ]

    operations = [
        migrations.RunPython(actualizar, restaurar),
    ]
