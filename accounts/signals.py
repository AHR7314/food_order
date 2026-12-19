import logging

from django.contrib.auth.signals import user_logged_in, user_logged_out, user_login_failed
from django.dispatch import receiver

logger = logging.getLogger(__name__)


def _ip(request):
    return request.META.get('REMOTE_ADDR', '-') if request else '-'


@receiver(user_logged_in)
def log_login(sender, request, user, **kwargs):
    logger.info('Login: user=%s role=%s ip=%s', user.username,
                getattr(user, 'role', '-'), _ip(request))


@receiver(user_logged_out)
def log_logout(sender, request, user, **kwargs):
    if user is not None:
        logger.info('Logout: user=%s ip=%s', user.username, _ip(request))


@receiver(user_login_failed)
def log_login_failed(sender, credentials, request=None, **kwargs):
    # فقط نام کاربری ثبت می‌شود؛ رمز عبور هرگز در لاگ نمی‌آید
    logger.warning('Failed login: username=%s ip=%s', credentials.get('username', '-'), _ip(request))