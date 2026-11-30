from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("servicios", "0003_alter_tipotrabajo_precio"),
    ]

    operations = [
        migrations.AddField(
            model_name="tipotrabajo",
            name="especialidades",
            field=models.ManyToManyField(
                blank=True,
                help_text="Especialidades que pueden realizar este trabajo (vacío = sin restricción).",
                related_name="tipos_trabajo",
                to="servicios.especialidad",
            ),
        ),
    ]
