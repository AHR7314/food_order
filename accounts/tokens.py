from django.contrib.auth.tokens import PasswordResetTokenGenerator


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    """توکن یک‌بارمصرف تأیید ایمیل.

    وضعیت email_verified در امضا هست؛ پس بعد از تأیید، همان لینک دیگر معتبر نیست.
    اعتبار زمانی از PASSWORD_RESET_TIMEOUT خوانده می‌شود.
    """

    def _make_hash_value(self, user, timestamp):
        return f'{user.pk}{user.email}{user.email_verified}{timestamp}'


email_token_generator = EmailVerificationTokenGenerator()