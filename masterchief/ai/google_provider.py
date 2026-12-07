"""Optional Google-hosted text models for Echo Chat."""

from __future__ import annotations

import os
import importlib
import re


GOOGLE_MODELS = {
    "gemini-4-hydrogen": "Gemini 4 Hydrogen",
    "gemini-3.8-flash": "Gemini 3.8 Flash",
    "gemini-3.6-flash": "Gemini 3.6 Flash",
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite",
    "gemini-3.1-flash-lite": "Gemini 3.1 Flash-Lite",
    "gemini-3-flash-preview": "Gemini 3 Flash (preview)",
    "gemini-2.5-pro": "Gemini 2.5 Pro (legacy access)",
    "gemini-2.5-flash": "Gemini 2.5 Flash (legacy access)",
    "gemini-2.5-flash-lite": "Gemini 2.5 Flash-Lite (legacy access)",
    "gemma-4-31b-it": "Gemma 4 31B",
    "gemma-4-26b-a4b-it": "Gemma 4 26B",
}


class GoogleProviderError(ValueError):
    """A configuration or API error suitable for display without credentials."""


def is_google_model_id(model: str) -> bool:
    return isinstance(model, str) and re.fullmatch(r"(?:gemini|gemma)-[a-z0-9][a-z0-9.-]{0,80}", model) is not None


def google_user_id(user_id: str) -> str:
    import hashlib

    return "google:" + hashlib.sha256(user_id.encode("utf-8")).hexdigest()


def google_session_id(session_id: str, style: str) -> str:
    if not isinstance(style, str) or style not in {"standard", "enhanced"}:
        raise GoogleProviderError("Google chat style must be standard or enhanced.")
    if not isinstance(session_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", session_id):
        raise GoogleProviderError("Invalid Google conversation ID.")
    return f"google:{style}:{session_id}"


def generate_google_text(
    model: str, message: str, history: list[dict[str, str]], instruction: str | None = None,
) -> str:
    if not is_google_model_id(model):
        raise GoogleProviderError("Invalid Google model ID.")
    api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        raise GoogleProviderError("Google is not configured. Set GEMINI_API_KEY on the server.")
    try:
        from google import genai
        from google.genai import errors, types
    except ImportError as exc:
        raise GoogleProviderError(
            "The optional Google GenAI SDK is not installed. Install requirements-gemini.txt."
        ) from exc

    transport_errors: list[type[Exception]] = []
    for module_name in ("httpx", "httpx2"):
        try:
            transport_errors.append(importlib.import_module(module_name).TransportError)
        except ModuleNotFoundError as exc:
            if exc.name != module_name:
                raise
    if not transport_errors:
        raise GoogleProviderError("The Google SDK HTTP transport is missing; reinstall the optional SDK.")
    try:
        with genai.Client(vertexai=False, api_key=api_key, http_options={"timeout": 120000}) as client:
            contents = [
                types.Content(
                    role="user" if turn["role"] == "user" else "model",
                    parts=[types.Part.from_text(text=turn["content"])],
                )
                for turn in history
            ]
            options = {"model": model, "history": contents}
            if instruction:
                options["config"] = types.GenerateContentConfig(system_instruction=instruction)
            chat = client.chats.create(**options)
            response = chat.send_message(message)
            text = response.text
    except errors.APIError as exc:
        status = getattr(exc, "code", None)
        if status == 429:
            raise GoogleProviderError("Google quota or rate limit reached. Check AI Studio limits.") from exc
        if status in {401, 403}:
            raise GoogleProviderError("Google rejected the API key or model access.") from exc
        if status == 404:
            raise GoogleProviderError("This Google model is unavailable for this project or region.") from exc
        raise GoogleProviderError(f"Google API request failed (status {status or 'unknown'}).") from exc
    except tuple(transport_errors) as exc:
        raise GoogleProviderError("Google could not be reached or the request timed out.") from exc
    except ValueError as exc:
        raise GoogleProviderError("Google returned an invalid or blocked response.") from exc
    if not isinstance(text, str) or not text.strip():
        raise GoogleProviderError("Google returned no text; the response may have been blocked or incomplete.")
    return text.strip()
