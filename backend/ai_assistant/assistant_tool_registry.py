"""Strict server-side registry for explicitly approved assistant tools."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Callable
from uuid import UUID
from fastapi import HTTPException


@dataclass(frozen=True)
class AssistantTool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[int, str, dict[str, Any]], dict[str, Any]]
    permission: str = "account"
    confirmation_required: bool = False


_TOOLS: dict[str, AssistantTool] = {}


def _json_safe(value: Any):
    """Normalize DB/provider values before passing results to Gemini or the API."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return str(value)


def register_tool(tool: AssistantTool) -> None:
    if not tool.name or "." not in tool.name:
        raise ValueError("Tool names must be namespaced, e.g. 'campaign.list_campaigns'.")
    if tool.name in _TOOLS:
        raise ValueError(f"Duplicate assistant tool: {tool.name}")
    if not callable(tool.handler):
        raise TypeError("Assistant tool handler must be callable.")
    _TOOLS[tool.name] = tool


def get_tool(name: str) -> AssistantTool | None:
    return _TOOLS.get(name)


def list_tools() -> list[dict[str, Any]]:
    return [
        {
            "name": item.name,
            "description": item.description,
            "parameters": item.parameters,
            "permission": item.permission,
            "confirmation_required": item.confirmation_required,
        }
        for item in sorted(_TOOLS.values(), key=lambda item: item.name)
    ]


def gemini_tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "type": "function",
            "name": item.name,
            "description": item.description,
            "parameters": item.parameters,
        }
        for item in sorted(_TOOLS.values(), key=lambda item: item.name)
    ]


def dispatch_tool(user_id: int, conversation_id: str, name: str, arguments: Any) -> dict[str, Any]:
    tool = get_tool(name)
    if tool is None:
        return {"success": False, "error": f"Unknown tool: {name}"}
    if not isinstance(arguments, dict):
        return {"success": False, "error": "Tool arguments must be a JSON object."}
    try:
        result = tool.handler(int(user_id), str(conversation_id), arguments)
        if not isinstance(result, dict):
            return {"success": True, "result": _json_safe(result)}
        return _json_safe(result)
    except HTTPException as exc:
        # HTTPException details in application routes are intentionally user-safe.
        return {"success": False, "error": str(exc.detail)[:500]}
    except Exception:
        # Keep driver details, SQL, stack traces and secrets in server logs only.
        return {"success": False, "error": "The requested tool could not be completed because of a server error."}
