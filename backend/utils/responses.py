"""
Standard API response utilities.
"""

from typing import Any, Dict, Optional


def success_response(message: str = "Success", data: Optional[Any] = None, **kwargs) -> Dict[str, Any]:
    """Create a standard success response."""
    response = {
        "success": True,
        "message": message,
    }
    if data is not None:
        response["data"] = data
    response.update(kwargs)
    return response


def error_response(
    message: str, error_code: Optional[str] = None, details: Optional[Any] = None, **kwargs
) -> Dict[str, Any]:
    """Create a standard error response."""
    response = {
        "success": False,
        "error": message,
    }
    if error_code:
        response["error_code"] = error_code
    if details:
        response["details"] = details
    response.update(kwargs)
    return response


def list_response(
    items: list, total: Optional[int] = None, page: Optional[int] = None, page_size: Optional[int] = None
) -> Dict[str, Any]:
    """Create a standard list response."""
    response = {
        "success": True,
        "items": items,
        "count": len(items),
    }
    if total is not None:
        response["total"] = total
    if page is not None:
        response["page"] = page
    if page_size is not None:
        response["page_size"] = page_size
    return response
