import re
from unittest import mock

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils.translation import gettext, override

from .models import User
from .tokens import email_token_generator

SIGNUP = {'username': 'newbie', 'email': 'newbie@example.com', 'phone': '0912', 'address': 'x',
          'role': 'customer', 'password1': 'Strong-pass-123', 'password2': 'Strong-pass-123'}


def link_from_outbox():
    body = mail.outbox[-1].body
    return re.search(r'http://testserver(/accounts/verify/\S+/)', body).group(1)


# زبان پیش‌فرض سایت فارسی است؛ متن‌های انگلیسی صفحه‌ها را فقط با زبان en می‌شود بررسی کرد
@override_settings(LANGUAGE_CODE='en')
class EmailVerificationTests(TestCase):
    def signup(self, **extra):
        return self.client.post(reverse('accounts:signup'), {**SIGNUP, **extra})

    def test_signup_creates_unverified_user_and_sends_email(self):
        resp = self.signup()
        self.assertRedirects(resp, reverse('accounts:signup_done'), fetch_redirect_response=False)
        user = User.objects.get(username='newbie')
        self.assertFalse(user.email_verified)
        self.assertTrue(user.is_active)
        self.assertNotIn('_auth_user_id', self.client.session)            # خودکار وارد نمی‌شود
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ['newbie@example.com'])
        self.assertIn('/accounts/verify/', mail.outbox[0].body)
        self.assertIn('newbie', mail.outbox[0].body)
        done = self.client.get(reverse('accounts:signup_done'))
        self.assertContains(done, 'newbie@example.com')
        # صفحه فقط یک‌بار قابل مشاهده است
        self.assertRedirects(self.client.get(reverse('accounts:signup_done')), reverse('accounts:signup'))

    def test_login_blocked_until_verified(self):
        self.signup()
        resp = self.client.post(reverse('accounts:login'),
                                {'username': 'newbie', 'password': 'Strong-pass-123'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'verify your email address first')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_verification_link_activates_and_is_single_use(self):
        self.signup()
        link = link_from_outbox()
        resp = self.client.get(link)
        self.assertRedirects(resp, reverse('accounts:login'))
        self.assertTrue(User.objects.get(username='newbie').email_verified)
        resp = self.client.post(reverse('accounts:login'),
                                {'username': 'newbie', 'password': 'Strong-pass-123'})
        self.assertEqual(resp.status_code, 302)                           # حالا وارد می‌شود
        self.client.logout()
        self.assertEqual(self.client.get(link).status_code, 400)          # لینک یک‌بارمصرف

    def test_invalid_links(self):
        self.signup()
        link = link_from_outbox()
        uid, token = link.strip('/').split('/')[-2:]
        self.assertEqual(self.client.get(
            reverse('accounts:verify_email', args=[uid, token[:-3] + 'abc'])).status_code, 400)
        self.assertEqual(self.client.get(
            reverse('accounts:verify_email', args=['MTIzNDU2', token])).status_code, 400)
        self.assertEqual(self.client.get(
            reverse('accounts:verify_email', args=['!!', token])).status_code, 400)
        self.assertFalse(User.objects.get(username='newbie').email_verified)

    @override_settings(PASSWORD_RESET_TIMEOUT=-1)
    def test_expired_link(self):
        self.signup()
        self.assertEqual(self.client.get(link_from_outbox()).status_code, 400)
        self.assertFalse(User.objects.get(username='newbie').email_verified)

    def test_token_from_other_user_is_rejected(self):
        other = User.objects.create_user('other', password='x', email='other@example.com')
        other.email_verified = False
        other.save()
        self.signup()
        user = User.objects.get(username='newbie')
        uid_new = link_from_outbox().strip('/').split('/')[-2]
        bad = email_token_generator.make_token(other)
        self.assertEqual(self.client.get(
            reverse('accounts:verify_email', args=[uid_new, bad])).status_code, 400)
        self.assertFalse(User.objects.get(pk=user.pk).email_verified)

    def test_duplicate_email_rejected_case_insensitive(self):
        User.objects.create_user('first', password='x', email='Newbie@Example.com')
        resp = self.signup()
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='newbie').exists())
        self.assertEqual(len(mail.outbox), 0)

    def test_email_is_required(self):
        resp = self.signup(email='')
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='newbie').exists())

    def test_resend_only_for_pending_accounts(self):
        self.signup()
        mail.outbox.clear()
        r = self.client.post(reverse('accounts:resend_verification'), {'email': 'NEWBIE@example.com'})
        self.assertRedirects(r, reverse('accounts:signup_done'), fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        self.assertContains(self.client.get(reverse('accounts:signup_done')), 'new link has been sent')
        # حساب تأییدشده یا ناشناس: ایمیل نمی‌رود ولی پاسخ یکسان است
        User.objects.create_user('ok', password='x', email='ok@example.com')
        mail.outbox.clear()
        for email in ('ok@example.com', 'nobody@example.com'):
            r = self.client.post(reverse('accounts:resend_verification'), {'email': email})
            self.assertRedirects(r, reverse('accounts:signup_done'), fetch_redirect_response=False)
            self.client.get(reverse('accounts:signup_done'))
        self.assertEqual(len(mail.outbox), 0)

    def test_users_created_outside_signup_are_verified(self):
        u = User.objects.create_user('admin2', password='pw12345!', email='a@b.com')
        self.assertTrue(u.email_verified)
        resp = self.client.post(reverse('accounts:login'), {'username': 'admin2', 'password': 'pw12345!'})
        self.assertEqual(resp.status_code, 302)

    def test_email_failure_is_logged_and_shown(self):
        with mock.patch('accounts.emails.send_mail', side_effect=OSError('smtp down')):
            with self.assertLogs('accounts', 'ERROR') as cm:
                self.signup()
        self.assertIn('Verification email failed: user=newbie', '\n'.join(cm.output))
        self.assertTrue(User.objects.filter(username='newbie').exists())
        done = self.client.get(reverse('accounts:signup_done'))
        self.assertContains(done, 'could not send the email')

    def test_logging_of_signup_and_verification(self):
        with self.assertLogs('accounts', 'INFO') as cm:
            self.signup()
        text = '\n'.join(cm.output)
        self.assertIn('Verification email sent: user=newbie', text)
        link = link_from_outbox()
        self.assertNotIn(link.strip('/').split('/')[-1], text)             # توکن در لاگ نیست
        with self.assertLogs('accounts', 'INFO') as cm:
            self.client.get(link)
        self.assertIn('Email verified: user=newbie', '\n'.join(cm.output))
        with self.assertLogs('accounts', 'WARNING') as cm:
            self.client.get(reverse('accounts:verify_email', args=['MQ', 'bad-token']))
        self.assertIn('Email verification failed', '\n'.join(cm.output))

    def test_persian_error_message_by_default(self):
        """با زبان پیش‌فرض (فارسی) پیام ورود تأییدنشده ترجمه می‌شود."""
        msgid = ('Please verify your email address first. '
                 'Check your inbox or request a new link.')
        with override('fa'):
            expected = gettext(msgid)
        self.assertNotEqual(expected, msgid)             # ترجمه در django.po وجود دارد
        with override_settings(LANGUAGE_CODE='fa'):
            self.signup()
            resp = self.client.post(reverse('accounts:login'),
                                    {'username': 'newbie', 'password': 'Strong-pass-123'})
        self.assertContains(resp, expected)
        self.assertNotContains(resp, msgid)