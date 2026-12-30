from datetime import timedelta

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from restaurants.models import Restaurant, Food
from .exceptions import OrderError
from .models import Cart, CartItem, DiscountCode, Order


class Base(TestCase):
    """داده‌ی مشترک تست‌ها: دو صاحب رستوران، دو مشتری، دو رستوران، غذا و کد تخفیف"""

    def setUp(self):
        self.owner1 = User.objects.create_user('owner1', password='x', role='owner')
        self.owner2 = User.objects.create_user('owner2', password='x', role='owner')
        self.c1 = User.objects.create_user('c1', password='x', role='customer', address='Addr 1')
        self.c2 = User.objects.create_user('c2', password='x', role='customer')
        self.r1 = Restaurant.objects.create(owner=self.owner1, name='Kebab House', address='a')
        self.r2 = Restaurant.objects.create(owner=self.owner2, name='Pizza Place', address='b')
        self.f1 = Food.objects.create(restaurant=self.r1, name='Kubideh', price=100000)
        self.f2 = Food.objects.create(restaurant=self.r1, name='Fish', price=50000, is_available=False)
        self.f3 = Food.objects.create(restaurant=self.r2, name='Pizza', price=80000)
        now = timezone.now()
        self.ok = DiscountCode.objects.create(
            restaurant=self.r1, code='OFF10', percent=10,
            valid_from=now - timedelta(days=1), valid_to=now + timedelta(days=5))
        self.expired = DiscountCode.objects.create(
            restaurant=self.r1, code='OLD', percent=10,
            valid_from=now - timedelta(days=9), valid_to=now - timedelta(days=1))
        self.inactive = DiscountCode.objects.create(
            restaurant=self.r1, code='OFF', percent=10, is_active=False,
            valid_from=now - timedelta(days=1), valid_to=now + timedelta(days=5))
        self.other = DiscountCode.objects.create(
            restaurant=self.r2, code='PIZZA', percent=50,
            valid_from=now - timedelta(days=1), valid_to=now + timedelta(days=5))


class ManagerTests(Base):
    def test_restaurant_search(self):
        self.assertEqual(list(Restaurant.objects.search('kebab')), [self.r1])
        self.assertEqual(list(Restaurant.objects.search('Pizza')), [self.r2])   # بر اساس نام رستوران یا غذا
        self.assertEqual(Restaurant.objects.search('').count(), 2)
        self.assertEqual(Restaurant.objects.search('i').count(), 2)            # distinct: تکراری نیست
        self.assertEqual(list(Restaurant.objects.owned_by(self.owner1)), [self.r1])

    def test_food_manager(self):
        self.assertEqual(list(Food.objects.available().filter(restaurant=self.r1)), [self.f1])
        self.assertEqual(list(self.r1.foods.available()), [self.f1])           # روی related manager هم کار می‌کند
        self.assertEqual(Food.objects.owned_by(self.owner2).count(), 1)

    def test_discount_validate(self):
        d, e = DiscountCode.objects.validate('OFF10', self.r1)
        self.assertEqual(d, self.ok)
        self.assertIsNone(e)
        for code, rest in (('NOPE', self.r1), ('OFF', self.r1), ('OLD', self.r1), ('PIZZA', self.r1)):
            d, e = DiscountCode.objects.validate(code, rest)
            self.assertIsNone(d)
            self.assertTrue(e, code)
        self.assertEqual(list(DiscountCode.objects.valid_for(self.r1)), [self.ok])

    def test_cart_methods(self):
        cart = Cart.objects.for_user(self.c1)
        self.assertEqual(Cart.objects.for_user(self.c1), cart)
        cart.add_food(self.f1)
        cart.add_food(self.f1)
        self.assertEqual(CartItem.objects.get(cart=cart, food=self.f1).quantity, 2)
        self.assertIsNone(cart.other_restaurant_of(self.f1))
        self.assertEqual(cart.other_restaurant_of(self.f3), self.r1)
        cart.add_food(self.f3, clear_first=True)
        self.assertEqual([i.food for i in cart.get_items()], [self.f3])
        self.assertEqual(cart.get_items()[0].line_total, 80000)

    def test_create_from_cart(self):
        cart = Cart.objects.for_user(self.c1)
        with self.assertRaises(OrderError):
            Order.objects.create_from_cart(cart, 'x')                          # سبد خالی
        cart.add_food(self.f1)
        cart.add_food(self.f1)
        order = Order.objects.create_from_cart(cart, 'Somewhere', self.ok)
        self.assertEqual((order.total_price, order.final_price), (200000, 180000))
        self.assertEqual(order.status, 'preparing')
        self.assertEqual(order.items.count(), 1)
        self.assertEqual(order.items.first().food_name, 'Kubideh')
        self.assertEqual(cart.items.count(), 0)
        self.assertEqual(list(Order.objects.for_customer(self.c1)), [order])
        self.assertEqual(list(Order.objects.for_owner(self.owner1)), [order])
        self.assertEqual(Order.objects.for_owner(self.owner2).count(), 0)

    def test_create_from_cart_unavailable_and_expired_discount(self):
        cart = Cart.objects.for_user(self.c1)
        cart.add_food(self.f1)
        CartItem.objects.create(cart=cart, food=self.f2)       # غذای ناموجود
        with self.assertRaises(OrderError):
            Order.objects.create_from_cart(cart, 'x')
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(cart.items.count(), 1)                # ناموجود حذف شد (و rollback نشد)
        self.ok.valid_to = timezone.now() - timedelta(minutes=1)
        self.ok.save()
        with self.assertRaises(OrderError):
            Order.objects.create_from_cart(cart, 'x', self.ok)  # اعتبار مجدد
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(cart.items.count(), 1)

    def test_create_from_cart_multiple_restaurants_rejected(self):
        cart = Cart.objects.for_user(self.c1)
        CartItem.objects.create(cart=cart, food=self.f1)
        CartItem.objects.create(cart=cart, food=self.f3)
        with self.assertRaises(OrderError):
            Order.objects.create_from_cart(cart, 'x')
        self.assertEqual(Order.objects.count(), 0)

    def test_order_status_rules(self):
        cart = Cart.objects.for_user(self.c1)
        cart.add_food(self.f1)
        order = Order.objects.create_from_cart(cart, 'x')
        self.assertEqual(order.allowed_next_statuses(), ['sent', 'canceled'])
        with self.assertRaises(OrderError):
            order.change_status('delivered')                                   # پرش مجاز نیست
        order.change_status('sent')
        with self.assertRaises(OrderError):
            order.cancel_by_customer()                                         # بعد از ارسال لغو ممنوع
        order.change_status('delivered')
        self.assertTrue(order.is_final)
        with self.assertRaises(OrderError):
            order.change_status('sent')
        order.refresh_from_db()
        self.assertEqual(order.status, 'delivered')

    def test_cancel_by_customer(self):
        cart = Cart.objects.for_user(self.c1)
        cart.add_food(self.f1)
        order = Order.objects.create_from_cart(cart, 'x')
        order.cancel_by_customer()
        order.refresh_from_db()
        self.assertEqual(order.status, 'canceled')


class ViewTests(Base):
    def login(self, user):
        self.client.force_login(user)

    def post(self, name, *args, **data):
        return self.client.post(reverse(name, args=args), data)

    def test_full_customer_flow(self):
        self.login(self.c1)
        r = self.post('orders:add_to_cart', self.f1.pk)
        self.assertRedirects(r, reverse('orders:cart'))
        self.post('orders:add_to_cart', self.f1.pk)
        self.assertEqual(CartItem.objects.get(food=self.f1).quantity, 2)
        # غذای ناموجود
        r = self.post('orders:add_to_cart', self.f2.pk)
        self.assertRedirects(r, reverse('restaurants:detail', args=[self.r1.pk]))
        self.assertFalse(CartItem.objects.filter(food=self.f2).exists())
        # تداخل رستوران: بدون تایید صفحه‌ی تایید، سبد دست‌نخورده
        r = self.post('orders:add_to_cart', self.f3.pk)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(CartItem.objects.filter(food=self.f3).exists())
        # کد تخفیف
        self.post('orders:apply_discount', code='OLD')
        self.assertNotIn('discount_code_id', self.client.session)
        self.post('orders:apply_discount', code='OFF10')
        self.assertEqual(self.client.session['discount_code_id'], self.ok.pk)
        self.assertEqual(self.client.get(reverse('orders:cart')).status_code, 200)
        # آدرس خالی
        r = self.post('orders:place_order', delivery_address='')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Order.objects.count(), 0)
        # ثبت موفق
        r = self.post('orders:place_order', delivery_address='My address')
        order = Order.objects.get()
        self.assertRedirects(r, reverse('orders:order_detail', args=[order.pk]))
        self.assertEqual((order.total_price, order.final_price), (200000, 180000))
        self.assertNotIn('discount_code_id', self.client.session)
        self.assertEqual(Cart.objects.get(user=self.c1).items.count(), 0)
        # لغو
        self.post('orders:order_cancel', order.pk)
        order.refresh_from_db()
        self.assertEqual(order.status, 'canceled')

    def test_cart_quantity_buttons_and_remove(self):
        self.login(self.c1)
        self.post('orders:add_to_cart', self.f1.pk)
        item = CartItem.objects.get()
        self.post('orders:cart_item_update', item.pk, action='inc')
        item.refresh_from_db()
        self.assertEqual(item.quantity, 2)
        self.post('orders:cart_item_update', item.pk, action='dec')
        self.post('orders:cart_item_update', item.pk, action='dec')            # در ۱ آیتم حذف می‌شود
        self.assertFalse(CartItem.objects.exists())
        self.post('orders:add_to_cart', self.f1.pk)
        self.post('orders:cart_item_remove', CartItem.objects.get().pk)
        self.assertFalse(CartItem.objects.exists())

    def test_cart_items_of_other_users_are_protected(self):
        cart = Cart.objects.for_user(self.c2)
        item = cart.add_food(self.f1)
        self.login(self.c1)
        self.assertEqual(self.post('orders:cart_item_update', item.pk, action='inc').status_code, 404)
        self.assertEqual(self.post('orders:cart_item_remove', item.pk).status_code, 404)

    def test_get_not_allowed_on_state_changing_views(self):
        self.login(self.c1)
        for name, args in (('orders:add_to_cart', [self.f1.pk]), ('orders:place_order', []),
                           ('orders:apply_discount', []), ('orders:remove_discount', [])):
            self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 405, name)

    def test_conflict_confirm_clears_cart(self):
        self.login(self.c1)
        self.post('orders:add_to_cart', self.f1.pk)
        self.post('orders:add_to_cart', self.f3.pk, confirm_clear='1')
        self.assertEqual([i.food for i in CartItem.objects.all()], [self.f3])

    def test_place_order_unavailable_food(self):
        self.login(self.c1)
        self.post('orders:add_to_cart', self.f1.pk)
        self.f1.is_available = False
        self.f1.save()
        r = self.post('orders:place_order', delivery_address='x')
        self.assertRedirects(r, reverse('orders:cart'))
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(CartItem.objects.count(), 0)

    def test_owner_status_flow_and_access(self):
        cart = Cart.objects.for_user(self.c1)
        cart.add_food(self.f1)
        order = Order.objects.create_from_cart(cart, 'x')
        self.login(self.owner1)
        self.post('orders:owner_order_set_status', order.pk, status='delivered')     # غیرمجاز
        order.refresh_from_db()
        self.assertEqual(order.status, 'preparing')
        self.post('orders:owner_order_set_status', order.pk, status='sent')
        order.refresh_from_db()
        self.assertEqual(order.status, 'sent')
        self.assertEqual(self.client.get(reverse('orders:owner_order_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('orders:owner_order_list') + '?status=sent').status_code, 200)
        # مالک دیگر
        self.login(self.owner2)
        self.assertEqual(self.client.get(reverse('orders:owner_order_detail', args=[order.pk])).status_code, 403)
        self.assertEqual(self.post('orders:owner_order_set_status', order.pk, status='delivered').status_code, 403)
        # مشتری به صفحات صاحب دسترسی ندارد؛ مشتری دیگر سفارش را نمی‌بیند
        self.login(self.c2)
        self.assertEqual(self.client.get(reverse('orders:owner_order_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('orders:order_detail', args=[order.pk])).status_code, 403)
        self.assertEqual(self.post('orders:order_cancel', order.pk).status_code, 403)
        # لغو سفارش ارسال‌شده توسط مشتری اصلی ممکن نیست
        self.login(self.c1)
        self.post('orders:order_cancel', order.pk)
        order.refresh_from_db()
        self.assertEqual(order.status, 'sent')

    def test_anonymous_users_are_redirected_to_login(self):
        for name in ('orders:cart', 'orders:order_list', 'orders:owner_order_list',
                     'restaurants:owner_dashboard', 'orders:discount_list'):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn(reverse('accounts:login'), r['Location'])

    def test_owner_restaurant_and_discount_views(self):
        self.login(self.owner1)
        self.assertEqual(self.client.get(reverse('restaurants:owner_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('restaurants:restaurant_edit', args=[self.r1.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('restaurants:restaurant_edit', args=[self.r2.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('restaurants:food_edit', args=[self.f3.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('orders:discount_list')).status_code, 200)
        self.assertEqual(self.client.get(reverse('orders:discount_edit', args=[self.other.pk])).status_code, 404)
        valid = {'valid_from': '2026-01-01T10:00', 'valid_to': '2030-01-01T10:00'}
        r = self.client.post(reverse('orders:discount_create'), {
            'restaurant': self.r1.pk, 'code': 'NEW5', 'percent': 5, 'is_active': 'on', **valid})
        self.assertRedirects(r, reverse('orders:discount_list'))
        self.assertTrue(DiscountCode.objects.filter(code='NEW5').exists())
        # رستوران دیگری
        r = self.client.post(reverse('orders:discount_create'), {
            'restaurant': self.r2.pk, 'code': 'BAD', 'percent': 5, **valid})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(DiscountCode.objects.filter(code='BAD').exists())
        # درصد نامعتبر و کد تکراری و بازه‌ی نادرست
        for code, percent, extra in (('BAD2', 150, valid), ('BAD3', 0, valid), ('OFF10', 5, valid),
                                     ('BAD4', 5, {'valid_from': '2030-01-01T10:00', 'valid_to': '2026-01-01T10:00'})):
            self.client.post(reverse('orders:discount_create'), {
                'restaurant': self.r1.pk, 'code': code, 'percent': percent, **extra})
        self.assertEqual(DiscountCode.objects.filter(code__in=['BAD2', 'BAD3', 'BAD4']).count(), 0)
        self.assertEqual(DiscountCode.objects.filter(code='OFF10').count(), 1)
        self.assertEqual(self.client.get(reverse('home') + '?q=pizza').status_code, 200)

    def test_owner_restaurant_and_food_crud(self):
        self.login(self.owner1)
        r = self.client.post(reverse('restaurants:restaurant_create'),
                             {'name': 'New R', 'address': 'a', 'description': '', 'phone': ''})
        self.assertRedirects(r, reverse('restaurants:owner_dashboard'))
        new = Restaurant.objects.get(name='New R')
        self.assertEqual(new.owner, self.owner1)                        # مالک از فرم گرفته نمی‌شود
        r = self.client.post(reverse('restaurants:food_create', args=[new.pk]),
                             {'name': 'Soup', 'price': 30000, 'description': '', 'is_available': 'on'})
        self.assertRedirects(r, reverse('restaurants:owner_dashboard'))
        food = Food.objects.get(name='Soup')
        self.client.post(reverse('restaurants:food_edit', args=[food.pk]),
                         {'name': 'Soup 2', 'price': 35000, 'description': ''})
        food.refresh_from_db()
        self.assertEqual((food.name, food.is_available), ('Soup 2', False))
        self.assertEqual(self.client.get(reverse('restaurants:food_delete', args=[food.pk])).status_code, 200)
        self.assertTrue(Food.objects.filter(pk=food.pk).exists())       # GET حذف نمی‌کند
        self.client.post(reverse('restaurants:food_delete', args=[food.pk]))
        self.assertFalse(Food.objects.filter(pk=food.pk).exists())
        # غذا برای رستوران دیگری ساخته نمی‌شود
        r = self.client.post(reverse('restaurants:food_create', args=[self.r2.pk]),
                             {'name': 'Hack', 'price': 1, 'description': ''})
        self.assertEqual(r.status_code, 404)