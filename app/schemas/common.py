from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.domain.errors import DomainError
from app.schemas.entries import validation_details

ModelT = TypeVar("ModelT", bound=BaseModel)


def parse(model: type[ModelT], data: dict[str, Any]) -> ModelT:
    """Validate form/API data, converting Pydantic errors into a DomainError with field details."""
    cleaned = {key: (None if value == "" else value) for key, value in data.items()}
    try:
        return model.model_validate(cleaned)
    except ValidationError as error:
        raise DomainError.many(validation_details(error)) from error
