from django.db import migrations, models


def calcular_tamanos(apps, schema_editor):
    Documento = apps.get_model("documentos", "Documento")
    for documento in Documento.objects.all().only("id", "archivo"):
        try:
            tamano = int(documento.archivo.size or 0)
        except (OSError, ValueError):
            tamano = 0
        Documento.objects.filter(pk=documento.pk).update(tamano_bytes=tamano)


class Migration(migrations.Migration):

    dependencies = [
        ("documentos", "0002_documento_atencion_documento_historia_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="documento",
            name="tamano_bytes",
            field=models.PositiveBigIntegerField(default=0),
        ),
        migrations.RunPython(calcular_tamanos, migrations.RunPython.noop),
    ]
