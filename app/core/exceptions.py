"""Application-level exception classes."""

from typing import Any


class AppError(Exception):
    """Base application error."""

    def __init__(self, message: str, status_code: int = 400, detail: Any = None):
        self.message = message
        self.status_code = status_code
        self.detail = detail
        super().__init__(message)


class NotFoundError(AppError):
    def __init__(self, entity: str, entity_id: str):
        super().__init__(f"{entity} with id={entity_id} not found", status_code=404)


class ForbiddenError(AppError):
    def __init__(self, message: str = "Operation forbidden", detail: Any = None):
        super().__init__(message, status_code=403, detail=detail)


class ConflictError(AppError):
    def __init__(self, message: str = "Conflict", detail: Any = None):
        super().__init__(message, status_code=409, detail=detail)


class ValidationError(AppError):
    def __init__(self, message: str, detail: Any = None):
        super().__init__(message, status_code=400, detail=detail)


class AIServiceError(AppError):
    def __init__(self, message: str = "AI service error", detail: Any = None):
        super().__init__(message, status_code=502, detail=detail)


class RateLimitError(AppError):
    """Raised when rate/budget limits are exceeded."""
    def __init__(self, message: str = "Rate limit exceeded", detail: Any = None):
        super().__init__(message, status_code=429, detail=detail)
