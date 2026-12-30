from urllib.parse import quote

from django.conf import settings
from django.core import mail
from django.test import TestCase
from django.urls import reverse

from accounts.models import User
from .models import Restaurant


class SessionCookieTests(TestCase):
    def setUp(self):
        self.owner = User.objects.create_user('o', password='x', role='owner')
        self.user = User.objects.create_user('u', password='pw12345!', role='customer')
        self.rs = [Restaurant.objects.create(owner=self.owner, name=f'R{i}', address='a')
                   for i in range(7)]

    def test_recent_restaurants_session(self):
        for r in self.rs:
            self.client.get(reverse('restaurants:detail', args=[r.pk]))
        self.client.get(reverse('restaurants:detail', args=[self.rs[4].pk]))   # دوباره: به ابتدا می‌آید
        ids = self.client.session['recent_restaurants']
        self.assertEqual(len(ids), 5)
        self.assertEqual(ids[0], self.rs[4].pk)
        self.assertEqual(len(set(ids)), 5)                                   # تکراری ندارد
        resp = self.client.get(reverse('home'))
        self.assertEqual([r.pk for r in resp.context['recent_restaurants']], ids)

    def test_last_search_cookie_persian(self):
        Restaurant.objects.create(owner=self.owner, name='کباب سرا', address='a')
        resp = self.client.get(reverse('home'), {'q': 'کباب'})
        cookie = resp.cookies['last_search']
        self.assertEqual(cookie.value, quote('کباب'))
        self.assertTrue(cookie['httponly'])
        self.assertEqual(cookie['samesite'], 'Lax')
        self.assertEqual(int(cookie['max-age']), 30 * 24 * 3600)
        resp = self.client.get(reverse('home'))
        self.assertEqual(resp.context['last_search'], 'کباب')                 # خوانده و دیکد می‌شود

    def test_clear_history(self):
        self.client.get(reverse('restaurants:detail', args=[self.rs[0].pk]))
        self.client.get(reverse('home'), {'q': 'R'})
        self.assertEqual(self.client.get(reverse('restaurants:clear_history')).status_code, 405)  # فقط POST
        resp = self.client.post(reverse('restaurants:clear_history'))
        self.assertRedirects(resp, reverse('home'))
        self.assertNotIn('recent_restaurants', self.client.session)
        self.assertEqual(resp.cookies['last_search'].value, '')
        self.assertEqual(self.client.get(reverse('home')).context['last_search'], '')

    def test_remember_me_login(self):
        resp = self.client.post(reverse('accounts:login'),
                                {'username': 'u', 'password': 'pw12345!', 'remember_me': 'on'})
        self.assertEqual(resp.status_code, 302)
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.assertEqual(int(resp.cookies['sessionid']['max-age']), settings.SESSION_COOKIE_AGE)
        self.assertTrue(resp.cookies['sessionid']['httponly'])

    def test_login_without_remember_me_expires_on_browser_close(self):
        resp = self.client.post(reverse('accounts:login'),
                                {'username': 'u', 'password': 'pw12345!'})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        self.assertEqual(resp.cookies['sessionid']['max-age'], '')            # بدون تاریخ انقضا

    def test_wrong_password_and_logout_flushes_session(self):
        resp = self.client.post(reverse('accounts:login'), {'username': 'u', 'password': 'bad'})
        self.assertEqual(resp.status_code, 200)
        self.client.post(reverse('accounts:login'), {'username': 'u', 'password': 'pw12345!'})
        self.client.get(reverse('restaurants:detail', args=[self.rs[0].pk]))
        self.assertIn('recent_restaurants', self.client.session)
        self.client.post(reverse('accounts:logout'))
        self.assertNotIn('recent_restaurants', self.client.session)           # logout سشن را پاک می‌کند
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_signup_flow_redirects_to_check_email_page(self):
        resp = self.client.post(reverse('accounts:signup'), {
            'username': 'newuser', 'email': 'a@b.com', 'phone': '09', 'address': 'x',
            'role': 'customer', 'password1': 'Strong-pass-123', 'password2': 'Strong-pass-123'})
        self.assertRedirects(resp, reverse('accounts:signup_done'), fetch_redirect_response=False)
        self.assertFalse(User.objects.get(username='newuser').email_verified)
        self.assertEqual(len(mail.outbox), 1)