"""Transient progress for active Echo chat requests in this server process."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from time import perf_counter

_lock = Lock()
_requests: dict[tuple[str, str], dict] = {}
_current: ContextVar[tuple[str, str] | None] = ContextVar("echo_request", default=None)


@contextmanager
def track_request(user: str, request_id: str):
    key = (user, request_id)
    with _lock:
        if key in _requests:
            raise ValueError("Echo request ID is already active.")
        progress = {
            "stage": "preparing", "stage_started": perf_counter(),
            "seconds": {}, "model_attempts": [],
        }
        _requests[key] = progress
    token = _current.set(key)
    try:
        yield progress
    finally:
        _current.reset(token)
        with _lock:
            _finish_stage(progress, perf_counter())
            _requests.pop(key, None)


def _finish_stage(progress: dict, now: float) -> None:
    stage = progress["stage"]
    seconds = progress["seconds"]
    seconds[stage] = seconds.get(stage, 0.0) + max(0.0, now - progress["stage_started"])
    progress["stage_started"] = now


def report_progress(stage: str) -> None:
    key = _current.get()
    if key is not None:
        with _lock:
            if key in _requests:
                progress = _requests[key]
                _finish_stage(progress, perf_counter())
                progress["stage"] = stage


def report_model_attempt(prompt_tokens_estimate: int, max_tokens: int) -> None:
    key = _current.get()
    if key is not None:
        with _lock:
            if key in _requests:
                _requests[key]["model_attempts"].append({
                    "estimated_prompt_tokens": prompt_tokens_estimate,
                    "max_output_tokens": max_tokens,
                })


def report_model_result(metrics: object) -> None:
    if not isinstance(metrics, dict):
        return
    key = _current.get()
    if key is not None:
        with _lock:
            if key in _requests and _requests[key]["model_attempts"]:
                attempt = _requests[key]["model_attempts"][-1]
                for name in ("prompt_tokens", "completion_tokens"):
                    value = metrics.get(name)
                    if type(value) is int and value >= 0:
                        attempt[name] = value
                for name in ("model_seconds", "prompt_eval_seconds", "decode_eval_seconds"):
                    seconds = metrics.get(name)
                    if type(seconds) in (float, int) and 0 <= seconds < 86400:
                        attempt[name] = seconds
                finish = metrics.get("finish_reason")
                if finish in ("stop", "length", "content_filter", "tool_calls"):
                    attempt["finish_reason"] = finish


def request_stage(user: str, request_id: str) -> str | None:
    with _lock:
        progress = _requests.get((user, request_id))
        return progress["stage"] if progress else None
