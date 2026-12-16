import logging

from rest_framework.response import Response
from rest_framework.views import exception_handler

logger = logging.getLogger("apps.errors")


def api_exception_handler(exc, context):
    """Return consistent JSON errors: {"detail": str, "errors": {...}}."""
    response = exception_handler(exc, context)
    if response is None:
        logger.exception("Unhandled API error", exc_info=exc)
        return Response({"detail": "An unexpected server error occurred."}, status=500)
    data = response.data
    if isinstance(data, dict) and "detail" in data:
        return response
    if isinstance(data, list):
        response.data = {"detail": " ".join(str(item) for item in data), "errors": data}
    else:
        first = ""
        if isinstance(data, dict):
            for key, value in data.items():
                msg = value[0] if isinstance(value, list) and value else value
                first = f"{key}: {msg}" if key != "non_field_errors" else str(msg)
                break
        response.data = {"detail": first or "Request failed.", "errors": data}
    return response
