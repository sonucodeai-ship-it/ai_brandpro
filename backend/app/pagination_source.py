"""
Shared pagination policy for FastAPI endpoints.

This module is the single source of truth for:
- the default page size;
- validation of page size and offset;
- supported sort direction and its default;
- common pagination response metadata.

Route modules remain responsible for their domain-specific filtering, access
control, SQL query, and selecting an allow-listed sort column. They should use
PaginationParams and build_pagination_response rather than reimplementing
pagination policy.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, TypeVar

from fastapi import Query

T = TypeVar("T")

# Change pagination defaults here; consumers that omit `limit` inherit this.
DEFAULT_PAGE_SIZE = 4
DEFAULT_OFFSET = 0
DEFAULT_SORT_DIRECTION = "desc"


class SortDirection(str, Enum):
    """Only SQL-safe sort direction keywords are accepted."""

    ASC = "asc"
    DESC = "desc"


class PaginationParams:
    """FastAPI dependency that centralizes pagination query parameters."""

    def __init__(
        self,
        limit: int = Query(default=DEFAULT_PAGE_SIZE, ge=1),
        offset: int = Query(default=DEFAULT_OFFSET, ge=0),
        direction: SortDirection = Query(default=SortDirection(DEFAULT_SORT_DIRECTION)),
    ) -> None:
        self.limit = limit
        self.offset = offset
        self.direction = direction


def build_pagination_response(
    *,
    items: list[T],
    total: int,
    pagination: PaginationParams,
    items_key: str = "items",
    success: bool = True,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a consistent response envelope for any paginated endpoint.

    `items_key` lets an endpoint preserve its existing response contract
    (for example, `transactions`) without creating a custom helper.

    `total` should be the count matching the same filters as the item query.
    `next_offset` is based on the number of returned rows, avoiding skipped
    rows when the final page contains fewer than `limit` items.
    """
    normalized_total = max(0, int(total))
    normalized_limit = int(pagination.limit)
    normalized_offset = int(pagination.offset)
    returned_count = len(items)
    has_next = normalized_offset + returned_count < normalized_total

    response: dict[str, Any] = {
        "success": bool(success),
        items_key: items,
        "total": normalized_total,
        "limit": normalized_limit,
        "offset": normalized_offset,
        "direction": pagination.direction.value,
        "has_next": has_next,
        "has_previous": normalized_offset > 0,
        "next_offset": normalized_offset + returned_count if has_next else None,
    }

    if extra:
        response.update(extra)

    return response
