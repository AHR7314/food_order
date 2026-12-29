from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.translation import gettext_lazy as _


class User(AbstractUser):
    class Role(models.TextChoices):
        CUSTOMER = 'customer', _('Customer')
        OWNER = 'owner', _('Restaurant owner')

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.CUSTOMER)
    phone = models.CharField(max_length=11, blank=True)
    address = models.TextField(blank=True)
    email_verified = models.BooleanField(_('Email verified'), default=True)

    def __str__(self):
        return self.username