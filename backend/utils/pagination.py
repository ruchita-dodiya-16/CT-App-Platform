"""
Pagination utilities for API endpoints.
"""

from typing import Generic, List, TypeVar

from fastapi import Query
from pydantic import BaseModel

T = TypeVar("T")


class PaginationParams(BaseModel):
    """Pagination parameters."""

    page: int = 1
    page_size: int = 20

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        return self.page_size


class PaginatedResult(BaseModel, Generic[T]):
    """Paginated result container."""

    items: List[T]
    total: int
    page: int
    page_size: int
    total_pages: int
    has_next: bool
    has_prev: bool


def get_pagination_params(
    page: int = Query(default=1, ge=1, description="Page number"), page_size: int = Query(default=20, ge=1, le=100)
) -> PaginationParams:
    """FastAPI dependency for pagination parameters."""
    return PaginationParams(page=page, page_size=page_size)


def paginate(items: List[T], total: int, params: PaginationParams) -> PaginatedResult[T]:
    """Create a paginated result from items."""
    total_pages = (total + params.page_size - 1) // params.page_size
    return PaginatedResult(
        items=items,
        total=total,
        page=params.page,
        page_size=params.page_size,
        total_pages=total_pages,
        has_next=params.page < total_pages,
        has_prev=params.page > 1,
    )
