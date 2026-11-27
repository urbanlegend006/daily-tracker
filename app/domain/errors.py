from dataclasses import dataclass, field
from typing import Any


@dataclass
class FieldError:
    code: str
    message: str
    field: str | None = None


class DomainError(Exception):
    """A recoverable business-rule failure shown to the user without a stack trace."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        field: str | None = None,
        status_code: int = 422,
        details: list[FieldError] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.status_code = status_code
        self.details = details or []
        self.extra = extra or {}

    @classmethod
    def many(cls, errors: list[FieldError], status_code: int = 422) -> "DomainError":
        first = errors[0]
        if len(errors) == 1:
            return cls(
                first.code,
                first.message,
                field=first.field,
                status_code=status_code,
                details=errors,
            )
        return cls(
            "validation_error",
            "Please correct the highlighted problems.",
            field=first.field,
            status_code=status_code,
            details=errors,
        )

    def as_dict(self, request_id: str | None = None) -> dict[str, Any]:
        return {
            "error": {
                "code": self.code,
                "message": self.message,
                "field": self.field,
                "details": [
                    {"code": item.code, "field": item.field, "message": item.message}
                    for item in self.details
                ],
                "request_id": request_id,
                **self.extra,
            }
        }


class ConflictError(DomainError):
    def __init__(
        self, message: str = "This record was changed by someone else. Reload and try again."
    ) -> None:
        super().__init__("conflict", message, status_code=409)


@dataclass
class Validation:
    """Collects errors and warnings so a form can show all problems at once."""

    errors: list[FieldError] = field(default_factory=list)
    warnings: list[FieldError] = field(default_factory=list)

    def error(self, code: str, message: str, field_name: str | None = None) -> None:
        self.errors.append(FieldError(code, message, field_name))

    def warn(self, code: str, message: str, field_name: str | None = None) -> None:
        self.warnings.append(FieldError(code, message, field_name))

    def raise_if_errors(self) -> None:
        if self.errors:
            raise DomainError.many(self.errors)


def check_version(current: int, submitted: int | None) -> None:
    """Optimistic concurrency: reject a write that was based on a stale copy of the record."""
    if submitted is not None and submitted != current:
        raise ConflictError()
