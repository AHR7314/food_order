from django import forms
from django.contrib.auth.forms import UserCreationForm, AuthenticationForm
from django.utils.translation import gettext_lazy as _

from .models import User


class BootstrapMixin:
    """به همه‌ی فیلدهای فرم کلاس Bootstrap می‌دهد."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs['class'] = 'form-check-input'
            elif isinstance(widget, forms.Select):
                widget.attrs['class'] = 'form-select'
            else:
                widget.attrs['class'] = 'form-control'


class SignUpForm(BootstrapMixin, UserCreationForm):
    email = forms.EmailField(label=_('Email'))     # برای تأیید ایمیل الزامی است

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ('username', 'email', 'phone', 'address', 'role')
        labels = {
            'username': _('Username'),
            'phone': _('Phone number'),
            'address': _('Address'),
            'role': _('Account type'),
        }
        widgets = {'address': forms.Textarea(attrs={'rows': 3})}

    def clean_email(self):
        email = self.cleaned_data['email'].strip()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_('A user with this email already exists.'))
        return email


class LoginForm(BootstrapMixin, AuthenticationForm):
    remember_me = forms.BooleanField(required=False, label=_('Remember me'))

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if not user.email_verified:
            raise forms.ValidationError(
                _('Please verify your email address first. '
                  'Check your inbox or request a new link.'),
                code='email_not_verified',
            )


class ResendVerificationForm(BootstrapMixin, forms.Form):
    email = forms.EmailField(label=_('Email'))