import logging

from django.conf import settings
from django.db import models, transaction
from django.utils import timezone
from django.utils.translation import gettext, gettext_lazy as _

from restaurants.models import Restaurant, Food
from .exceptions import OrderError
from .utils import calculate_prices

logger = logging.getLogger(__name__)


# ====================== کد تخفیف ======================

class DiscountCodeManager(models.Manager):
    """Manager کد تخفیف: اعتبارسنجی (نمودار ۲) و فیلتر بر اساس مالک."""

    def owned_by(self, user):
        return (self.filter(restaurant__owner=user)
                .select_related('restaurant').order_by('-valid_to'))

    def valid_for(self, restaurant):
        """کدهای فعال و در بازه‌ی زمانی معتبر یک رستوران"""
        now = timezone.now()
        return self.filter(restaurant=restaurant, is_active=True,
                           valid_from__lte=now, valid_to__gte=now)

    def validate(self, code, restaurant):
        """چهار شرط نمودار ۲. خروجی: (کد تخفیف, پیام خطا)"""
        code = (code or '').strip()
        try:
            discount = self.get(code=code)
        except self.model.DoesNotExist:
            logger.info('Discount rejected: code=%r reason=not_found', code)
            return None, gettext('Invalid discount code.')
        if not discount.is_active:
            logger.info('Discount rejected: code=%r reason=inactive', code)
            return None, gettext('This discount code is not active.')
        now = timezone.now()
        if not (discount.valid_from <= now <= discount.valid_to):
            logger.info('Discount rejected: code=%r reason=expired', code)
            return None, gettext('This discount code has expired or is not valid yet.')
        if discount.restaurant_id != restaurant.id:
            logger.info('Discount rejected: code=%r reason=wrong_restaurant restaurant=%s',
                        code, restaurant.pk)
            return None, gettext('This discount code cannot be used for this restaurant.')
        logger.debug('Discount accepted: code=%r restaurant=%s', code, restaurant.pk)
        return discount, None


class DiscountCode(models.Model):
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE,
                                   related_name='discount_codes')
    code = models.CharField(max_length=20, unique=True)
    percent = models.PositiveIntegerField(help_text=_('Discount percent (1 to 100)'))
    is_active = models.BooleanField(default=True)
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField()

    objects = DiscountCodeManager()

    def __str__(self):
        return self.code


# ====================== سبد خرید ======================

class CartManager(models.Manager):
    def for_user(self, user):
        """سبد کاربر؛ اگر نبود ساخته می‌شود."""
        cart, _created = self.get_or_create(user=user)
        return cart


class Cart(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                                related_name='cart')
    created_at = models.DateTimeField(auto_now_add=True)

    objects = CartManager()

    def __str__(self):
        return f'Cart of {self.user}'

    def get_items(self):
        """آیتم‌ها همراه با جمع هر ردیف (line_total)"""
        items = list(self.items.select_related('food', 'food__restaurant'))
        for item in items:
            item.line_total = item.food.price * item.quantity
        return items

    def other_restaurant_of(self, food):
        """اگر سبد غذای رستوران دیگری دارد، آن رستوران را برمی‌گرداند (نمودار ۱)."""
        other = (self.items.exclude(food__restaurant_id=food.restaurant_id)
                 .select_related('food__restaurant').first())
        return other.food.restaurant if other else None

    def add_food(self, food, clear_first=False):
        """افزودن غذا: تعداد زیاد می‌شود یا آیتم جدید ساخته می‌شود."""
        if clear_first:
            self.items.all().delete()
            logger.info('Cart cleared (restaurant switch): user=%s', self.user_id)
        item, created = CartItem.objects.get_or_create(cart=self, food=food)
        if not created:
            item.quantity += 1
            item.save(update_fields=['quantity'])
        logger.debug('Cart add: user=%s food=%s quantity=%s', self.user_id, food.pk, item.quantity)
        return item


class CartItem(models.Model):
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name='items')
    food = models.ForeignKey(Food, on_delete=models.CASCADE)
    quantity = models.PositiveIntegerField(default=1)

    class Meta:
        unique_together = ('cart', 'food')

    def __str__(self):
        return f'{self.food.name} x {self.quantity}'


# ====================== سفارش ======================

class OrderManager(models.Manager):
    """Manager سفارش: فیلتر بر اساس نقش و ساخت سفارش از سبد (نمودار ۳)."""

    def for_customer(self, user):
        return self.filter(user=user).select_related('restaurant').order_by('-created_at')

    def for_owner(self, user):
        return (self.filter(restaurant__owner=user)
                .select_related('user', 'restaurant').order_by('-created_at'))

    def create_from_cart(self, cart, delivery_address, discount=None):
        items = list(cart.items.select_related('food', 'food__restaurant'))

        # سبد خالی؟
        if not items:
            logger.warning('Order rejected: user=%s reason=empty_cart', cart.user_id)
            raise OrderError(gettext('Your cart is empty.'))
        if len({item.food.restaurant_id for item in items}) > 1:
            logger.warning('Order rejected: user=%s reason=multiple_restaurants', cart.user_id)
            raise OrderError(gettext('Your cart contains foods from more than one restaurant.'))
        restaurant = items[0].food.restaurant

        # همه‌ی غذاها هنوز در دسترس‌اند؟ (حذف ناموجودها قبل از تراکنش انجام می‌شود تا برگردانده نشود)
        unavailable = [item for item in items if not item.food.is_available]
        if unavailable:
            for item in unavailable:
                item.delete()
            logger.warning('Order rejected: user=%s reason=unavailable_foods foods=%s',
                           cart.user_id, [item.food_id for item in unavailable])
            raise OrderError(gettext(
                'Some foods are no longer available and were removed from your cart.'))

        # اعتبارسنجی مجدد کد تخفیف در لحظه‌ی ثبت
        if discount is not None:
            discount_code_value = discount.code
            discount, error = DiscountCode.objects.validate(discount_code_value, restaurant)
            if error:
                logger.warning('Order rejected: user=%s reason=invalid_discount code=%r',
                               cart.user_id, discount_code_value)
                raise OrderError(gettext(
                    'The discount code is no longer valid. Please review your cart.'))

        total, _discount_amount, final_price = calculate_prices(items, discount)

        # تراکنش اتمیک: یا همه‌چیز انجام می‌شود یا هیچ‌چیز
        try:
            with transaction.atomic():
                order = self.create(
                    user=cart.user,
                    restaurant=restaurant,
                    discount_code=discount,
                    status=Order.Status.PREPARING,
                    delivery_address=delivery_address,
                    total_price=total,
                    final_price=final_price,
                )
                OrderItem.objects.bulk_create([
                    OrderItem(order=order, food=item.food, food_name=item.food.name,
                              price=item.food.price, quantity=item.quantity)
                    for item in items
                ])
                cart.items.all().delete()
        except Exception:
            # تراکنش برگردانده شده است؛ خطا همراه با جزئیات ثبت و دوباره پرتاب می‌شود
            logger.exception('Order creation failed (rolled back): user=%s restaurant=%s',
                             cart.user_id, restaurant.pk)
            raise

        logger.info('Order created: id=%s user=%s restaurant=%s items=%s total=%s final=%s discount=%s',
                    order.pk, cart.user_id, restaurant.pk, len(items), total, final_price,
                    discount.code if discount else '-')
        return order


class Order(models.Model):
    class Status(models.TextChoices):
        PREPARING = 'preparing', _('Preparing')
        SENT = 'sent', _('Sent')
        DELIVERED = 'delivered', _('Delivered')
        CANCELED = 'canceled', _('Canceled')

    # قانون انتقال وضعیت (نمودار ۴)
    FINAL_STATUSES = ('delivered', 'canceled')
    ALLOWED_TRANSITIONS = {
        'preparing': ['sent', 'canceled'],
        'sent': ['delivered'],
        'delivered': [],
        'canceled': [],
    }

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
                             related_name='orders')
    restaurant = models.ForeignKey(Restaurant, on_delete=models.CASCADE,
                                   related_name='orders')
    discount_code = models.ForeignKey(DiscountCode, on_delete=models.SET_NULL,
                                      null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices,
                              default=Status.PREPARING)
    delivery_address = models.TextField()
    total_price = models.DecimalField(max_digits=12, decimal_places=0)
    final_price = models.DecimalField(max_digits=12, decimal_places=0)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = OrderManager()

    def __str__(self):
        return f'Order {self.pk} - {self.user}'

    @property
    def is_final(self):
        return self.status in self.FINAL_STATUSES

    def allowed_next_statuses(self):
        return self.ALLOWED_TRANSITIONS.get(self.status, [])

    def change_status(self, new_status, by=None):
        """تغییر وضعیت توسط رستوران؛ در صورت نقض قانون OrderError می‌دهد."""
        if self.is_final:
            logger.warning('Status change rejected: order=%s status=%s requested=%s reason=final by=%s',
                           self.pk, self.status, new_status, by)
            raise OrderError(gettext('This order is closed and cannot be changed.'))
        if new_status not in self.allowed_next_statuses():
            logger.warning('Status change rejected: order=%s status=%s requested=%s reason=not_allowed by=%s',
                           self.pk, self.status, new_status, by)
            raise OrderError(gettext('Invalid status change.'))
        old_status = self.status
        self.status = new_status
        self.save(update_fields=['status'])
        logger.info('Order status changed: order=%s %s->%s by=%s', self.pk, old_status, new_status, by)

    def cancel_by_customer(self, by=None):
        """لغو توسط مشتری فقط در وضعیت preparing (نمودار ۵)."""
        if self.status != self.Status.PREPARING:
            logger.warning('Cancel rejected: order=%s status=%s by=%s', self.pk, self.status, by)
            raise OrderError(gettext('This order can no longer be canceled.'))
        self.status = self.Status.CANCELED
        self.save(update_fields=['status'])
        logger.info('Order canceled by customer: order=%s by=%s', self.pk, by)


class OrderItem(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name='items')
    food = models.ForeignKey(Food, on_delete=models.SET_NULL, null=True)
    food_name = models.CharField(max_length=100)
    price = models.DecimalField(max_digits=10, decimal_places=0)
    quantity = models.PositiveIntegerField()

    def __str__(self):
        return f'{self.food_name} x {self.quantity}'