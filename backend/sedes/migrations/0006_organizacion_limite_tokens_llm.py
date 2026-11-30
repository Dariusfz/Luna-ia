from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("sedes", "0005_horarios_iniciales"),
    ]

    operations = [
        migrations.AddField(
            model_name="organizacion",
            name="limite_tokens_llm_mensual",
            field=models.PositiveBigIntegerField(
                default=0,
                help_text="Tokens de IA incluidos por mes. 0 = sin límite.",
            ),
        ),
        migrations.AddField(
            model_name="organizacion",
            name="consumo_llm_bloqueado",
            field=models.BooleanField(
                default=False,
                help_text="Bloquea nuevas llamadas al LLM aunque queden tokens.",
            ),
        ),
    ]
