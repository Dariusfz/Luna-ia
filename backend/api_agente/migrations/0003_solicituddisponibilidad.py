import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("agenda", "0011_backfill_atencion_trabajos"),
        ("api_agente", "0002_conversacion_agente_activo"),
        ("pacientes", "0006_historiaclinica_historicalhistoriaclinica_and_more"),
        ("sedes", "0005_horarios_iniciales"),
        ("servicios", "0004_tipotrabajo_especialidades"),
        ("users", "0009_doctor_especialidades_m2m"),
    ]

    operations = [
        migrations.AlterField(
            model_name="conversacionwhatsapp",
            name="estado",
            field=models.CharField(
                choices=[
                    ("inicio", "Inicio"),
                    ("esperando_sede", "Esperando sede"),
                    ("esperando_datos", "Esperando datos del paciente"),
                    ("esperando_confirmacion", "Esperando confirmación"),
                    (
                        "esperando_disponibilidad",
                        "Esperando disponibilidad de la clínica",
                    ),
                    ("esperando_horario", "Esperando elegir horario"),
                    ("cerrada", "Cerrada"),
                ],
                default="inicio",
                max_length=30,
            ),
        ),
        migrations.CreateModel(
            name="SolicitudDisponibilidad",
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
                ("fecha_deseada", models.DateField(blank=True, null=True)),
                ("hora_deseada", models.TimeField(blank=True, null=True)),
                (
                    "estado",
                    models.CharField(
                        choices=[
                            ("pendiente", "Esperando respuesta del administrador"),
                            (
                                "confirmando",
                                "Horarios interpretados, esperando confirmación",
                            ),
                            ("ofrecida", "Horarios enviados al paciente"),
                            ("aceptada", "Aceptada por el paciente"),
                            ("rechazada", "Rechazada o sin horarios"),
                            ("cancelada", "Cancelada"),
                        ],
                        default="pendiente",
                        max_length=20,
                    ),
                ),
                ("opciones", models.JSONField(blank=True, default=list)),
                ("texto_admin", models.TextField(blank=True)),
                ("admin_telefono", models.CharField(blank=True, max_length=20)),
                ("creada", models.DateTimeField(auto_now_add=True)),
                ("actualizada", models.DateTimeField(auto_now=True)),
                (
                    "atencion",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="solicitudes_disponibilidad",
                        to="agenda.atencion",
                    ),
                ),
                (
                    "conversacion",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="solicitudes_disponibilidad",
                        to="api_agente.conversacionwhatsapp",
                    ),
                ),
                (
                    "doctor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="solicitudes_disponibilidad",
                        to="users.doctor",
                    ),
                ),
                (
                    "paciente",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="solicitudes_disponibilidad",
                        to="pacientes.paciente",
                    ),
                ),
                (
                    "sede",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="solicitudes_disponibilidad",
                        to="sedes.sede",
                    ),
                ),
                (
                    "tipo_trabajo",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="solicitudes_disponibilidad",
                        to="servicios.tipotrabajo",
                    ),
                ),
            ],
            options={
                "verbose_name": "solicitud de disponibilidad",
                "verbose_name_plural": "solicitudes de disponibilidad",
                "ordering": ["-creada"],
            },
        ),
    ]
