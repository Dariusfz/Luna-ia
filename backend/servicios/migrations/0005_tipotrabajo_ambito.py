from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("servicios", "0004_tipotrabajo_especialidades"),
    ]

    operations = [
        migrations.AddField(
            model_name="tipotrabajo",
            name="ambito",
            field=models.CharField(
                choices=[
                    ("interno", "Solo en la clínica"),
                    ("externo", "Solo en clínicas externas"),
                    ("ambos", "En la clínica y en externas"),
                ],
                default="interno",
                help_text="Dónde se ofrece este trabajo. El agente solo ofrece los internos y ambos.",
                max_length=10,
            ),
        ),
    ]
