from django.conf import settings
from django.db import models
from django.db.models import Q


class RestaurantManager(models.Manager):
    """Manager رستوران: جستجو و فیلتر بر اساس مالک."""

    def search(self, q):
        q = (q or '').strip()
        restaurants = self.all()
        if q:
            restaurants = restaurants.filter(
                Q(name__icontains=q) | Q(foods__name__icontains=q)
            ).distinct()
        return restaurants

    def owned_by(self, user):
        return self.filter(owner=user)

    def from_ids(self, ids):
        found = self.in_bulk(ids)
        return [found[pk] for pk in ids if pk in found]


class FoodManager(models.Manager):
    """Manager غذا: غذاهای در دسترس و غذاهای متعلق به یک صاحب."""

    def available(self):
        return self.filter(is_available=True)

    def owned_by(self, user):
        return self.filter(restaurant__owner=user)


class Restaurant(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                              related_name='restaurants')
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    address = models.CharField(max_length=255)
    phone = models.CharField(max_length=15, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = RestaurantManager()

    def __str__(self):
        return self.name


class Food(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE,
                                   related_name='foods')
    name = models.CharField(max_length=100)
    price = models.DecimalField(max_digits=10, decimal_places=0)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to='foods/', blank=True, null=True)
    is_available = models.BooleanField(default=True)

    objects = FoodManager()

    def __str__(self):
        return f'{self.name} - {self.restaurant.name}'