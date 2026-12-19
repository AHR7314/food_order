import logging
import time

logger = logging.getLogger(__name__)


class RequestLogMiddleware:
    """هر درخواست را ثبت می‌کند: روش، آدرس، وضعیت پاسخ، مدت و کاربر."""

    SKIP_PREFIXES = ('/static/', '/media/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.monotonic()
        response = self.get_response(request)
        if not request.path.startswith(self.SKIP_PREFIXES):
            duration_ms = (time.monotonic() - start) * 1000
            user = request.user.username if request.user.is_authenticated else 'anonymous'
            level = logging.WARNING if response.status_code >= 400 else logging.INFO
            logger.log(level, '%s %s -> %s (%.0f ms) user=%s',
                       request.method, request.path, response.status_code, duration_ms, user)
        return response