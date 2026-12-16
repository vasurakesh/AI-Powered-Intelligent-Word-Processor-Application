import logging
import time

logger = logging.getLogger("apps.requests")


class RequestLoggingMiddleware:
    """Logs slow or failing API requests (never request bodies)."""

    SLOW_MS = 1500

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.perf_counter()
        response = self.get_response(request)
        elapsed = (time.perf_counter() - start) * 1000
        if response.status_code >= 500 or elapsed > self.SLOW_MS:
            logger.warning("%s %s -> %s in %.0fms", request.method, request.path, response.status_code, elapsed)
        return response
