from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from sedes.models import Organizacion

from .services import crear_suscripcion_trial


@receiver(post_save, sender=Organizacion, dispatch_uid="suscripcion_inicial")
def crear_al_crear_organizacion(sender, instance, created, **kwargs):
    if created:
        crear_suscripcion_trial(instance)
