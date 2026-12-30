from datetime import timedelta
from unittest import mock

from django.urls import reverse

from accounts.models import User
from .exceptions import OrderError
from .models import Cart, CartItem, DiscountCode, Order, OrderItem
from .tests import Base


def joined(cm):
    return '\n'.join(cm.output)


class LoggingTests(Base):
    def test_login_logout_and_failed_login(self):
        self.c1.set_password('pw12345!')
        self.c1.save()
        with self.assertLogs('accounts', 'WARNING') as cm:
            self.client.post(reverse('accounts:login'), {'username': 'c1', 'password': 'BAD-secret-1'})
        text = joined(cm)
        self.assertIn('Failed login: username=c1', text)
        self.assertNotIn('BAD-secret-1', text)                      # رمز عبور در لاگ نیست
        with self.assertLogs('accounts', 'INFO') as cm:
            self.client.post(reverse('accounts:login'), {'username': 'c1', 'password': 'pw12345!'})
        self.assertIn('Login: user=c1 role=customer', joined(cm))
        with self.assertLogs('accounts', 'INFO') as cm:
            self.client.post(reverse('accounts:logout'))
        self.assertIn('Logout: user=c1', joined(cm))

    def test_signup_logged(self):
        with self.assertLogs('accounts', 'INFO') as cm:
            self.client.post(reverse('accounts:signup'), {
                'username': 'newbie', 'email': 'a@b.com', 'phone': '09', 'address': 'x',
                'role': 'customer', 'password1': 'Strong-pass-123', 'password2': 'Strong-pass-123'})
        self.assertIn('Signup: user=newbie role=customer', joined(cm))

    def test_access_denied_logged(self):
        self.client.force_login(self.c1)
        with self.assertLogs('accounts', 'WARNING') as cm:
            r = self.client.get(reverse('orders:owner_order_list'))
        self.assertEqual(r.status_code, 403)
        self.assertIn('Access denied: user=c1 role=customer required=owner', joined(cm))

    def test_order_created_and_rejections(self):
        cart = Cart.objects.for_user(self.c1)
        with self.assertLogs('orders', 'WARNING') as cm:
            with self.assertRaises(OrderError):
                Order.objects.create_from_cart(cart, 'x')
        self.assertIn('reason=empty_cart', joined(cm))
        cart.add_food(self.f1)
        with self.assertLogs('orders', 'INFO') as cm:
            order = Order.objects.create_from_cart(cart, 'addr', self.ok)
        self.assertIn(f'Order created: id={order.pk} user={self.c1.pk}', joined(cm))
        self.assertIn('discount=OFF10', joined(cm))
        cart.add_food(self.f1)
        CartItem.objects.create(cart=cart, food=self.f2)
        with self.assertLogs('orders', 'WARNING') as cm:
            with self.assertRaises(OrderError):
                Order.objects.create_from_cart(cart, 'x')
        self.assertIn('reason=unavailable_foods', joined(cm))

    def test_discount_rejections_logged(self):
        with self.assertLogs('orders', 'INFO') as cm:
            DiscountCode.objects.validate('NOPE', self.r1)
            DiscountCode.objects.validate('OFF', self.r1)
            DiscountCode.objects.validate('OLD', self.r1)
            DiscountCode.objects.validate('PIZZA', self.r1)
        text = joined(cm)
        for reason in ('not_found', 'inactive', 'expired', 'wrong_restaurant'):
            self.assertIn(f'reason={reason}', text)

    def test_status_change_logged(self):
        cart = Cart.objects.for_user(self.c1)
        cart.add_food(self.f1)
        order = Order.objects.create_from_cart(cart, 'x')
        with self.assertLogs('orders', 'INFO') as cm:
            order.change_status('sent', by=self.owner1)
        self.assertIn(f'Order status changed: order={order.pk} preparing->sent by=owner1', joined(cm))
        with self.assertLogs('orders', 'WARNING') as cm:
            with self.assertRaises(OrderError):
                order.change_status('preparing', by=self.owner1)
        self.assertIn('reason=not_allowed', joined(cm))
        with self.assertLogs('orders', 'WARNING') as cm:
            with self.assertRaises(OrderError):
                order.cancel_by_customer(by=self.c1)
        self.assertIn('Cancel rejected', joined(cm))

    def test_forbidden_order_access_logged(self):
        cart = Cart.objects.for_user(self.c1)
        cart.add_food(self.f1)
        order = Order.objects.create_from_cart(cart, 'x')
        self.client.force_login(self.owner2)
        with self.assertLogs('orders', 'WARNING') as cm:
            r = self.client.get(reverse('orders:owner_order_detail', args=[order.pk]))
        self.assertEqual(r.status_code, 403)
        self.assertIn(f'Forbidden: user=owner2 tried to access order #{order.pk}', joined(cm))

    def test_transaction_failure_is_logged_and_rolled_back(self):
        cart = Cart.objects.for_user(self.c1)
        cart.add_food(self.f1)
        with mock.patch.object(OrderItem.objects, 'bulk_create', side_effect=RuntimeError('db down')):
            with self.assertLogs('orders', 'ERROR') as cm:
                with self.assertRaises(RuntimeError):
                    Order.objects.create_from_cart(cart, 'x')
        text = joined(cm)
        self.assertIn('Order creation failed (rolled back)', text)
        self.assertIn('RuntimeError: db down', text)                  # traceback ثبت شده
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(cart.items.count(), 1)                        # سبد دست‌نخورده

    def test_restaurant_and_food_crud_logged(self):
        self.client.force_login(self.owner1)
        with self.assertLogs('restaurants', 'INFO') as cm:
            self.client.post(reverse('restaurants:restaurant_create'),
                             {'name': 'New R', 'address': 'a', 'description': '', 'phone': ''})
        self.assertIn('Restaurant created:', joined(cm))
        with self.assertLogs('restaurants', 'INFO') as cm:
            self.client.post(reverse('restaurants:food_delete', args=[self.f1.pk]))
        self.assertIn(f'Food deleted: id={self.f1.pk} by=owner1', joined(cm))

    def test_request_middleware_logs(self):
        with self.assertLogs('config.middleware', 'INFO') as cm:
            self.client.get(reverse('home'))
        self.assertIn('GET / -> 200', joined(cm))
        self.assertIn('user=anonymous', joined(cm))
        with self.assertLogs('config.middleware', 'WARNING') as cm:
            self.client.get('/restaurants/9999/')
        self.assertIn('-> 404', joined(cm))