import logging

from django.conf import settings
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from django.utils.translation import gettext as _

from .tokens import email_token_generator

logger = logging.getLogger(__name__)


def send_verification_email(request, user):
    """ایمیل تأیید را می‌فرستد. خروجی: True در صورت موفقیت."""
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = email_token_generator.make_token(user)
    link = request.build_absolute_uri(reverse('accounts:verify_email', args=[uid, token]))
    subject = _('Verify your email address')
    body = render_to_string('accounts/email/verify_email.txt', {'user': user, 'link': link})
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, [user.email], fail_silently=False)
    except Exception:
        logger.exception('Verification email failed: user=%s', user.username)
        return False
    logger.info('Verification email sent: user=%s', user.username)
    if settings.DEBUG:
        # فقط در حالت توسعه: کنسول متن ایمیل را با خط‌شکنی نشان می‌دهد و لینک شکسته دیده می‌شود،
        # پس لینک کامل در app.log (سطح DEBUG) هم ثبت می‌شود. در حالت عادی لینک و توکن لاگ نمی‌شوند.
        logger.debug('Verification link (dev only) for %s: %s', user.username, link)
    return True