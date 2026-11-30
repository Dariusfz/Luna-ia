import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("api_agente", "0003_solicituddisponibilidad"),
        ("sedes", "0006_organizacion_limite_tokens_llm"),
    ]

    operations = [
        migrations.CreateModel(
            name="ConsumoLLM",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "origen",
                    models.CharField(
                        choices=[
                            ("agente", "Agente WhatsApp"),
                            ("asistente", "Asistente interno"),
                            ("admin", "Disponibilidad de admin"),
                            ("otro", "Otro"),
                        ],
                        db_index=True,
                        default="otro",
                        max_length=20,
                    ),
                ),
                ("modelo", models.CharField(blank=True, max_length=100)),
                ("tokens_entrada", models.PositiveBigIntegerField(default=0)),
                ("tokens_salida", models.PositiveBigIntegerField(default=0)),
                ("tokens_total", models.PositiveBigIntegerField(default=0)),
                (
                    "costo_estimado",
                    models.DecimalField(
                        decimal_places=6,
                        default=0,
                        help_text="Costo estimado en la moneda configurada (por defecto USD).",
                        max_digits=12,
                    ),
                ),
                ("referencia", models.CharField(blank=True, max_length=120)),
                ("creado", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "organizacion",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="consumos_llm",
                        to="sedes.organizacion",
                    ),
                ),
            ],
            options={
                "verbose_name": "consumo de LLM",
                "verbose_name_plural": "consumos de LLM",
                "ordering": ["-creado"],
                "indexes": [
                    models.Index(
                        fields=["organizacion", "creado"],
                        name="consumo_org_fecha_idx",
                    )
                ],
            },
        ),
    ]
