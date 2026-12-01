"""Error responses as the OpenAPI schema describes them.

Two shapes, both produced by apps/core/exceptions.py:

- detail and code: authentication and permission errors, domain errors (403
  action_not_allowed, 409 state_conflict, which may add fields such as the
  current status), throttling.
- errors by field, {"field": ["message"]}: validation (400).
"""

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, inline_serializer
from rest_framework import serializers

ERROR = inline_serializer(
    name="Error",
    fields={
        "detail": serializers.CharField(help_text="For people, in Spanish."),
        "code": serializers.CharField(
            required=False, help_text="For programs, e.g. state_conflict or no_session."
        ),
    },
)


def error(description: str) -> OpenApiResponse:
    return OpenApiResponse(ERROR, description=description)


def validation_error(description: str = "Invalid input.") -> OpenApiResponse:
    return OpenApiResponse(
        OpenApiTypes.OBJECT,
        description=f'{description} Errors by field: {{"field": ["message"]}}.',
    )
