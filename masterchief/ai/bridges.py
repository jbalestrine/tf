"""Optional web-framework adapters for the shared Echo AI engine."""

from __future__ import annotations

from typing import Any

from .engine import get_ai_engine


def create_flask_blueprint(root_dir: str = "."):
    from flask import Blueprint, jsonify, request
    from flask_login import current_user

    blueprint = Blueprint("masterchief_ai", __name__)

    @blueprint.post("/api/ai/chat")
    def flask_chat():
        payload = request.get_json(silent=True) or {}
        result = get_ai_engine(root_dir).respond(
            str(payload.get("message", "")),
            session_id=str(payload.get("session_id", "default")),
            user_id=(
                str(current_user.get_id())
                if getattr(current_user, "is_authenticated", False)
                else "web_user"
            ),
            page_summary=payload.get("page_summary"),
            mode=payload.get("mode", "chat"),
        )
        return jsonify(result)

    return blueprint


def create_fastapi_router(root_dir: str = "."):
    from fastapi import APIRouter

    router = APIRouter()

    @router.post("/api/ai/chat")
    def fastapi_chat(payload: dict):
        return get_ai_engine(root_dir).respond(
            str(payload.get("message", "")),
            session_id=str(payload.get("session_id", "default")),
            user_id="web_user",
            page_summary=payload.get("page_summary"),
            mode=payload.get("mode", "chat"),
        )

    return router


def django_chat_view(root_dir: str = "."):
    from django.http import JsonResponse
    from django.views.decorators.http import require_POST
    import json

    @require_POST
    def view(request: Any):
        payload = json.loads(request.body or b"{}")
        return JsonResponse(
            get_ai_engine(root_dir).respond(
                str(payload.get("message", "")),
                session_id=str(payload.get("session_id", "default")),
                user_id=(
                    getattr(getattr(request, "user", None), "get_username", lambda: "")()
                    or "web_user"
                ),
                page_summary=payload.get("page_summary"),
                mode=payload.get("mode", "chat"),
            )
        )

    return view


def streamlit_chat(message: str, session_state: Any, root_dir: str = ".") -> dict[str, Any]:
    """Use Streamlit session state and native page switching without importing Streamlit."""
    session_id = str(session_state.setdefault("echo_session_id", "streamlit"))
    result = get_ai_engine(root_dir).respond(
        message,
        session_id=session_id,
        user_id="streamlit",
        mode=session_state.get("echo_mode", "chat"),
    )
    for call in result.get("tool_calls", []):
        if call.get("client_action") == "navigate":
            routes = session_state.get("echo_streamlit_pages", {})
            target_page = routes.get(call.get("route")) if isinstance(routes, dict) else None
            if target_page:
                import streamlit as st

                st.switch_page(target_page)
    return result


def streamlit_switch_page(route: str) -> None:
    import streamlit as st

    st.switch_page(route)
