"""Standardized DRF error envelope for BMcoins public APIs."""
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler


class BMcoinsAPIException(APIException):
    """Base domain exception producing the standard error envelope."""

    status_code = status.HTTP_400_BAD_REQUEST
    error_code = "BAD_REQUEST"
    default_detail = "The request could not be processed."

    def __init__(self, detail=None, code=None, status_code=None, details=None):
        if status_code is not None:
            self.status_code = status_code
        self.error_code = code or self.error_code
        self.extra_details = details if details is not None else {}
        super().__init__(detail=detail or self.default_detail, code=self.error_code)


def _derive_error_code(exc, response: Response) -> str:
    if isinstance(exc, BMcoinsAPIException):
        return exc.error_code
    status_code = response.status_code
    mapping = {
        400: "VALIDATION_ERROR",
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        405: "METHOD_NOT_ALLOWED",
        429: "RATE_LIMITED",
    }
    return mapping.get(status_code, "API_ERROR")


def bmcoins_exception_handler(exc, context):
    """Wrap all DRF exceptions into `{ "error": { "code", "message", "details" } }`."""
    response = exception_handler(exc, context)
    if response is None:
        return None

    code = _derive_error_code(exc, response)
    details = {}

    if isinstance(exc, BMcoinsAPIException):
        message = str(exc.detail)
        details = exc.extra_details
    elif isinstance(response.data, dict):
        if "detail" in response.data and len(response.data) == 1:
            message = str(response.data["detail"])
        else:
            message = "Invalid request payload."
            details = response.data
    elif isinstance(response.data, list):
        message = "; ".join(str(item) for item in response.data)
    else:
        message = str(response.data)

    response.data = {
        "error": {
            "code": code,
            "message": message,
            "details": details,
        }
    }
    return response
