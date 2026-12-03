from django.db import migrations, models


def asignar_almacenamiento(apps, schema_editor):
    Plan = apps.get_model("suscripciones", "Plan")
    cuotas = {"basico": 10, "profesional": 50, "clinica": 150}
    for codigo, gb in cuotas.items():
        Plan.objects.filter(codigo=codigo).update(limite_almacenamiento_gb=gb)


class Migration(migrations.Migration):

    dependencies = [
        ("suscripciones", "0007_modulos_por_plan"),
    ]

    operations = [
        migrations.AddField(
            model_name="plan",
            name="limite_almacenamiento_gb",
            field=models.PositiveIntegerField(
                default=0,
                help_text="GB de documentos clínicos incluidos. 0 = sin límite.",
            ),
        ),
        migrations.RunPython(asignar_almacenamiento, migrations.RunPython.noop),
    ]
