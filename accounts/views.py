import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.views import LoginView
from django.shortcuts import render, redirect
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
from django.utils.translation import gettext as _

from .emails import send_verification_email
from .forms import SignUpForm, LoginForm, ResendVerificationForm
from .models import User
from .tokens import email_token_generator

logger = logging.getLogger(__name__)


def signup(request):
    if request.user.is_authenticated:
        return redirect('home')

    if request.method == 'POST':
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.email_verified = False          # تا تأیید ایمیل نمی‌تواند وارد شود
            user.save()
            logger.info('Signup: user=%s role=%s', user.username, user.role)
            sent = send_verification_email(request, user)
            request.session['verify_email'] = user.email
            request.session['verify_sent'] = sent
            return redirect('accounts:signup_done')
    else:
        form = SignUpForm()

    return render(request, 'accounts/signup.html', {'form': form})


def signup_done(request):
    """صفحه‌ی «ایمیل خود را بررسی کنید» (پس از ثبت‌نام یا ارسال دوباره)"""
    email = request.session.pop('verify_email', None)
    if email is None:
        return redirect('accounts:signup')
    return render(request, 'accounts/signup_done.html', {
        'email': email,
        'sent': request.session.pop('verify_sent', True),
        'resent': request.session.pop('verify_resent', False),
    })


def verify_email(request, uidb64, token):
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64)))
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    if user is not None and email_token_generator.check_token(user, token):
        user.email_verified = True
        user.save(update_fields=['email_verified'])
        logger.info('Email verified: user=%s', user.username)
        messages.success(request, _('Your email has been verified. You can log in now.'))
        return redirect('accounts:login')

    logger.warning('Email verification failed: uid=%s', uidb64)
    return render(request, 'accounts/verify_invalid.html', status=400)


def resend_verification(request):
    form = ResendVerificationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        email = form.cleaned_data['email']
        user = User.objects.filter(email__iexact=email, email_verified=False).first()
        if user is not None:
            send_verification_email(request, user)
        else:
            logger.info('Resend verification: no pending account for the given email')
        # پاسخ همیشه یکسان است تا وجود یا عدم وجود ایمیل فاش نشود
        request.session['verify_email'] = email
        request.session['verify_resent'] = True
        return redirect('accounts:signup_done')
    return render(request, 'accounts/resend_verification.html', {'form': form})


class RememberMeLoginView(LoginView):
    """ورود با گزینه‌ی «مرا به خاطر بسپار» (مدیریت طول عمر session)."""
    template_name = 'accounts/login.html'
    authentication_form = LoginForm

    def form_valid(self, form):
        response = super().form_valid(form)
        remember = form.cleaned_data.get('remember_me')
        logger.debug('Login session: user=%s remember_me=%s', form.get_user().username, bool(remember))
        if remember:
            self.request.session.set_expiry(settings.SESSION_COOKIE_AGE)
        else:
            self.request.session.set_expiry(0)
        return response