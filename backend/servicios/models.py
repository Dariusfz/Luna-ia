from django.core.validators import MaxValueValidator
from django.db import models

from config.validadores import MENSAJE_MONTO_MAXIMO, MONTO_MAXIMO


class Especialidad(models.Model):
    """Catálogo de especialidades de los doctores (ortodoncia, endodoncia, cirugía...)."""

    nombre = models.CharField(max_length=100, unique=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "especialidad"
        verbose_name_plural = "especialidades"

    def __str__(self):
        return self.nombre


class TipoTrabajo(models.Model):
    """
    Catálogo de tipos de trabajo (ej. limpieza, extracción, ortodoncia).
    `precio` es el costo de referencia del tratamiento en HNL; cada atención
    registra además lo realmente cobrado.

    Las especialidades indican qué doctores pueden realizar el trabajo. Si el
    tipo no tiene especialidades asignadas no restringe (trabajo general).
    """

    class Ambito(models.TextChoices):
        INTERNO = "interno", "Solo en la clínica"
        EXTERNO = "externo", "Solo en clínicas externas"
        AMBOS = "ambos", "En la clínica y en externas"

    nombre = models.CharField(max_length=100, unique=True)
    descripcion = models.TextField(blank=True)
    precio = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0,
        help_text="Costo de referencia (HNL)",
        validators=[MaxValueValidator(MONTO_MAXIMO, message=MENSAJE_MONTO_MAXIMO)],
    )
    especialidades = models.ManyToManyField(
        "Especialidad",
        blank=True,
        related_name="tipos_trabajo",
        help_text="Especialidades que pueden realizar este trabajo (vacío = sin restricción).",
    )
    ambito = models.CharField(
        max_length=10,
        choices=Ambito.choices,
        default=Ambito.INTERNO,
        help_text="Dónde se ofrece este trabajo. El agente solo ofrece los internos y ambos.",
    )
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "tipo de trabajo"
        verbose_name_plural = "tipos de trabajo"

    @property
    def disponible_en_clinica(self) -> bool:
        return self.ambito in (self.Ambito.INTERNO, self.Ambito.AMBOS)

    @property
    def disponible_en_externa(self) -> bool:
        return self.ambito in (self.Ambito.EXTERNO, self.Ambito.AMBOS)

    def __str__(self):
        return self.nombre


def doctor_puede_realizar(doctor, tipos) -> bool:
    """
    True si el doctor cubre las especialidades de todos los tipos de trabajo.

    Un tipo sin especialidades no restringe: puede realizarlo cualquier doctor.
    Un tipo con varias especialidades requiere que el doctor tenga al menos una.
    """
    doctor_especialidades = set(doctor.especialidades.values_list("pk", flat=True))
    for tipo in tipos:
        requeridas = set(tipo.especialidades.values_list("pk", flat=True))
        if requeridas and not requeridas & doctor_especialidades:
            return False
    return True
