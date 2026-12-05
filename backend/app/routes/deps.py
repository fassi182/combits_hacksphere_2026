from functools import wraps
from fastapi import HTTPException

from app.database.repositories import (
    ConflictError,
    NotFoundError,
    StoreRepository,
    ValidationDomainError,
)


def get_repository() -> StoreRepository:
    """FastAPI dependency returning the store repository (overridable in tests)."""
    return StoreRepository()


def handle_domain_errors(fn):
    """Map repository domain exceptions cleanly to HTTP status codes."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except NotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValidationDomainError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    return wrapper
