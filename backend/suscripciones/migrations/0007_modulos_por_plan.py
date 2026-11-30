from django.db import migrations

MODULOS = {
    "basico": [
        "pacientes",
        "agenda",
        "historia",
        "documentos",
        "caja",
        "whatsapp",
    ],
    "profesional": [
        "pacientes",
        "agenda",
        "historia",
        "documentos",
        "caja",
        "analitica",
        "asistente",
        "whatsapp",
        "externas",
    ],
    "clinica": [
        "pacientes",
        "agenda",
        "historia",
        "documentos",
        "caja",
        "analitica",
        "asistente",
        "whatsapp",
        "externas",
        "inventario",
    ],
}


def sembrar_modulos(apps, schema_editor):
    Plan = apps.get_model("suscripciones", "Plan")
    for codigo, modulos in MODULOS.items():
        plan = Plan.objects.filter(codigo=codigo).first()
        if plan is not None and not plan.modulos:
            plan.modulos = modulos
            plan.save(update_fields=["modulos"])


class Migration(migrations.Migration):
    dependencies = [("suscripciones", "0006_plan_modulos")]

    operations = [migrations.RunPython(sembrar_modulos, migrations.RunPython.noop)]
