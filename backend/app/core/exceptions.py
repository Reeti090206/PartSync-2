from typing import Any, Dict, Optional

from fastapi import HTTPException, status


class AppException(HTTPException):
    """Standardized domain exception matching PartSync API error envelope."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            status_code=status_code,
            detail={
                "error": {
                    "code": code,
                    "message": message,
                    "details": details or {},
                }
            },
        )


def not_found(code: str = "NOT_FOUND", message: str = "Resource not found.") -> AppException:
    return AppException(status.HTTP_404_NOT_FOUND, code, message)
