import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.views import LoginView
from django.shortcuts import render, redirect
from django.utils.translation import gettext as _

from .forms import SignUpForm, LoginForm

logger = logging.getLogger(__name__)


def signup(request):
    if request.user.is_authenticated:
        return redirect('home')

    if request.method == 'POST':
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            logger.info('Signup: user=%s role=%s', user.username, user.role)
            login(request, user)
            messages.success(request, _('Registration completed successfully.'))
            return redirect('home')
    else:
        form = SignUpForm()

    return render(request, 'accounts/signup.html', {'form': form})


class RememberMeLoginView(LoginView):
    """ورود با گزینه‌ی «مرا به خاطر بسپار» (مدیریت طول عمر session)."""
    template_name = 'accounts/login.html'
    authentication_form = LoginForm

    def form_valid(self, form):
        response = super().form_valid(form)
        remember = form.cleaned_data.get('remember_me')
        logger.debug('Login session: user=%s remember_me=%s', form.get_user().username, bool(remember))
        if remember:
            # session تا SESSION_COOKIE_AGE (۱۴ روز) می‌ماند
            self.request.session.set_expiry(settings.SESSION_COOKIE_AGE)
        else:
            # session با بسته شدن مرورگر پایان می‌یابد
            self.request.session.set_expiry(0)
        return response