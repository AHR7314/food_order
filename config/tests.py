"""تست‌های سراسری: بارگذاری همه‌ی صفحه‌ها، ناوبری بر اساس نقش، و چندزبانگی."""
from django.test import override_settings
from django.urls import reverse
from django.utils.translation import gettext, override

from orders.models import Cart, Order
from orders.tests import Base


class PagesSmokeTests(Base):
    """همه‌ی صفحه‌ها با قالب‌های واقعی بدون خطا بارگذاری می‌شوند."""

    def setUp(self):
        super().setUp()
        cart = Cart.objects.for_user(self.c1)
        cart.add_food(self.f1)
        self.order = Order.objects.create_from_cart(cart, 'Addr 1', self.ok)
        cart.add_food(self.f1)            # سبد پر برای صفحه‌ی سبد

    def assert_ok(self, name, *args, query=''):
        resp = self.client.get(reverse(name, args=args) + query)
        self.assertEqual(resp.status_code, 200, f'{name} -> {resp.status_code}')
        return resp

    def test_public_pages(self):
        self.assert_ok('home')
        self.assert_ok('home', query='?q=kebab')
        self.assert_ok('restaurants:detail', self.r1.pk)
        self.assert_ok('accounts:login')
        self.assert_ok('accounts:signup')
        self.assert_ok('accounts:resend_verification')

    def test_customer_pages(self):
        self.client.force_login(self.c1)
        resp = self.assert_ok('orders:cart')
        self.assertContains(resp, 'Kubideh')
        self.assert_ok('orders:order_list')
        resp = self.assert_ok('orders:order_detail', self.order.pk)
        self.assertContains(resp, 'OFF10')
        resp = self.assert_ok('restaurants:detail', self.r1.pk)
        self.assertContains(resp, reverse('orders:add_to_cart', args=[self.f1.pk]))
        self.assertNotContains(resp, reverse('orders:add_to_cart', args=[self.f2.pk]))   # ناموجود

    def test_owner_pages(self):
        self.client.force_login(self.owner1)
        self.assert_ok('restaurants:owner_dashboard')
        self.assert_ok('restaurants:restaurant_create')
        self.assert_ok('restaurants:restaurant_edit', self.r1.pk)
        self.assert_ok('restaurants:food_create', self.r1.pk)
        self.assert_ok('restaurants:food_edit', self.f1.pk)
        self.assert_ok('restaurants:food_delete', self.f1.pk)
        self.assert_ok('orders:owner_order_list')
        self.assert_ok('orders:owner_order_list', query='?status=preparing')
        resp = self.assert_ok('orders:owner_order_detail', self.order.pk)
        self.assertContains(resp, 'name="status"')                       # دکمه‌های تغییر وضعیت
        self.assert_ok('orders:discount_list')
        self.assert_ok('orders:discount_create')
        self.assert_ok('orders:discount_edit', self.ok.pk)

    def test_messages_are_rendered_after_actions(self):
        self.client.force_login(self.c1)
        resp = self.client.post(reverse('orders:add_to_cart', args=[self.f2.pk]), follow=True)
        self.assertContains(resp, 'alert-danger')                        # MESSAGE_TAGS: error -> danger
        resp = self.client.post(reverse('orders:add_to_cart', args=[self.f1.pk]), follow=True)
        self.assertContains(resp, 'alert-success')

    def test_error_pages(self):
        self.client.force_login(self.c1)
        resp = self.client.get(reverse('orders:owner_order_list'))
        self.assertEqual(resp.status_code, 403)
        self.assertContains(resp, 'alert-danger', status_code=403)
        self.assertEqual(self.client.get('/restaurants/99999/').status_code, 404)

    def test_navigation_depends_on_role(self):
        anon = self.client.get(reverse('home')).content.decode()
        self.assertIn(reverse('accounts:login'), anon)
        self.assertNotIn(reverse('orders:cart'), anon)
        self.client.force_login(self.c1)
        cust = self.client.get(reverse('home')).content.decode()
        self.assertIn(reverse('orders:cart'), cust)
        self.assertNotIn(reverse('restaurants:owner_dashboard'), cust)
        self.client.force_login(self.owner1)
        own = self.client.get(reverse('home')).content.decode()
        self.assertIn(reverse('restaurants:owner_dashboard'), own)
        self.assertNotIn(reverse('orders:cart'), own)


class I18nTests(Base):
    def test_default_language_is_persian_rtl(self):
        resp = self.client.get(reverse('home'))
        self.assertContains(resp, 'lang="fa"')
        self.assertContains(resp, 'dir="rtl"')
        self.assertContains(resp, 'bootstrap.rtl.min.css')

    def test_switch_to_english_ltr_and_cookie(self):
        resp = self.client.post(reverse('set_language'), {'language': 'en', 'next': '/'})
        cookie = resp.cookies['django_language']
        self.assertEqual(cookie.value, 'en')
        self.assertEqual(cookie['samesite'], 'Lax')
        self.assertEqual(int(cookie['max-age']), 60 * 60 * 24 * 365)
        resp = self.client.get(reverse('home'))
        self.assertContains(resp, 'lang="en"')
        self.assertContains(resp, 'dir="ltr"')
        self.assertNotContains(resp, 'bootstrap.rtl.min.css')

    def test_translation_catalog_is_compiled(self):
        """اگر compile_messages.py اجرا نشده باشد این تست خطا می‌دهد."""
        with override('fa'):
            self.assertNotEqual(gettext('Restaurants'), 'Restaurants')
        with override('en'):
            self.assertEqual(gettext('Restaurants'), 'Restaurants')

    @override_settings(LANGUAGE_CODE='en')
    def test_english_page_text(self):
        resp = self.client.get(reverse('home'))
        self.assertContains(resp, 'Restaurants')