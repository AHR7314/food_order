import logging
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

logger = logging.getLogger(__name__)


def role_required(role):
    """فقط کاربر واردشده با نقش مشخص اجازه‌ی ورود دارد."""
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if request.user.role != role:
                logger.warning('Access denied: user=%s role=%s required=%s path=%s',
                               request.user.username, request.user.role, role, request.path)
                raise PermissionDenied
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorator