#!/usr/bin/env python3
"""Minimal LLM worker.

Attempts to generate using the local `llama_cpp` binding if available,
otherwise sends the prompt to an Ollama server (if configured).

Reads the prompt from stdin and prints JSON {"text": "..."} on success,
or {"error": "..."} on failure.
"""
import sys
import json
import argparse
import os
import threading
import time

_RESPONSE_GRAMMAR = r'''
root ::= ws "{" ws "\"response\"" ws ":" ws string ws "," ws "\"tool_calls\"" ws ":" ws toolcalls ws "}" ws
toolcalls ::= "[" ws (toolcall (ws "," ws toolcall)*)? "]"
toolcall ::= "{" ws "\"name\"" ws ":" ws string ws "," ws "\"arguments\"" ws ":" ws object ws "}"
object ::= "{" ws (pair (ws "," ws pair)*)? "}"
pair ::= string ws ":" ws value
array ::= "[" ws (value (ws "," ws value)*)? "]"
value ::= string | number | object | array | "true" | "false" | "null"
number ::= ("-"? ([0-9] | [1-9] [0-9]*)) ("." [0-9]+)? ([eE] [-+]? [0-9]+)?
string ::= "\"" ([^"\\\x7F\x00-\x1F] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F] [0-9a-fA-F]))* "\""
ws ::= [ \t\n]*
'''


def _llama_thread_count() -> int:
    return max(2, (os.cpu_count() or 4) // 2)


def _llama_batch_thread_count() -> int:
    try:
        return max(1, int(os.environ.get('ECHO_LLM_BATCH_THREADS', '0'))) if os.environ.get('ECHO_LLM_BATCH_THREADS') else _llama_thread_count()
    except ValueError:
        return _llama_thread_count()


# Delay importing llama_cpp until actually needed to avoid importing
# native bindings during pytest/module import time.
import requests


def try_llama(model_path: str, prompt: str, max_tokens: int, temperature: float):
    try:
        # delayed import
        from llama_cpp import Llama as _Llama
    except Exception as e:
        return None, f"llama_cpp import failed: {e}"
    try:
        ctx = int(os.environ.get('ECHO_LLM_CTX', '8192'))
        try:
            model = _Llama(
                model_path=model_path,
                n_ctx=ctx,
                n_threads=_llama_thread_count(),
            )
        except Exception:
            if ctx <= 4096:
                raise
            model = _Llama(
                model_path=model_path,
                n_ctx=4096,
                n_threads=_llama_thread_count(),
            )
    except Exception as e:
        return None, f"Failed to instantiate Llama: {e}"
    try:
        if hasattr(model, 'create'):
            resp = model.create(prompt=prompt, max_tokens=int(max_tokens), temperature=float(temperature))
            if isinstance(resp, dict):
                choices = resp.get('choices') or []
                if choices:
                    text = choices[0].get('text') or choices[0].get('content')
                    return text, None
            if hasattr(resp, 'text'):
                return str(resp.text), None
        # fallback: try callable
        if callable(model):
            out = model(prompt, max_tokens=int(max_tokens), temperature=float(temperature))
            if isinstance(out, dict):
                choices = out.get('choices') or []
                if choices:
                    text = choices[0].get('text') or choices[0].get('content')
                    return text, None
            if isinstance(out, str):
                return out, None
    except Exception as e:
        return None, str(e)
    finally:
        try:
            if hasattr(model, 'close'):
                model.close()
        except Exception:
            pass
    return None, 'No usable generation method on Llama binding'


def try_ollama(model: str, prompt: str, max_tokens: int, temperature: float):
    try:
        ollama_url = os.environ.get('OLLAMA_URL', 'http://localhost:11434')
        resp = requests.post(f"{ollama_url}/api/generate", json={'model': model, 'prompt': prompt, 'max_tokens': max_tokens, 'temperature': temperature}, timeout=20)
        if resp.ok:
            data = resp.json()
            text = data.get('text') or data.get('response') or (data.get('choices') and data['choices'][0].get('text'))
            return text, None
        return None, f'Ollama returned {resp.status_code}'
    except Exception as e:
        return None, f'Ollama request failed: {e}'

def _generate_loaded(model, prompt: str, max_tokens: int, temperature: float, grammar=None, deadline_seconds=None):
    kwargs = {
        'max_tokens': int(max_tokens),
        'temperature': float(temperature),
    }
    if grammar is not None:
        kwargs['grammar'] = grammar
    deadline_hit = []
    if deadline_seconds:
        # Stop cleanly before the server-side timeout so the loaded model is never killed mid-reply.
        stop_at = time.perf_counter() + float(deadline_seconds)

        def _past_deadline(_input_ids, _logits):
            if time.perf_counter() >= stop_at:
                deadline_hit.append(True)
                return True
            return False

        try:
            from llama_cpp import StoppingCriteriaList

            kwargs['stopping_criteria'] = StoppingCriteriaList([_past_deadline])
        except ImportError:
            pass
    ctx = getattr(getattr(model, '_ctx', None), 'ctx', None)
    native_read = None
    if ctx:
        from llama_cpp import llama_cpp as binding

        reset = getattr(binding, 'llama_reset_timings', None)
        read = getattr(binding, 'llama_get_timings', None)
        if callable(reset) and callable(read):
            reset(ctx)
            native_read = read
    started = time.perf_counter()
    out = model(prompt, **kwargs)
    metrics = {'model_seconds': time.perf_counter() - started}
    if deadline_hit:
        metrics['deadline_reached'] = True
    if native_read is not None:
        native = native_read(ctx)
        if native is not None and (native.n_p_eval or native.n_eval):
            metrics['prompt_eval_seconds'] = native.t_p_eval_ms / 1000
            metrics['decode_eval_seconds'] = native.t_eval_ms / 1000
    if isinstance(out, dict):
        usage = out.get('usage')
        if isinstance(usage, dict):
            for name in ('prompt_tokens', 'completion_tokens'):
                value = usage.get(name)
                if type(value) is int and value >= 0:
                    metrics[name] = value
        choices = out.get('choices') or []
        if choices:
            finish = choices[0].get('finish_reason')
            if finish in ('stop', 'length', 'content_filter', 'tool_calls'):
                metrics['finish_reason'] = finish
            return choices[0].get('text') or choices[0].get('content'), metrics
    if isinstance(out, str):
        return out, metrics
    return None, metrics


def serve(model_path: str):
    """Keep the native model isolated in one serialized, reusable worker process."""
    from llama_cpp import Llama

    ctx = int(os.environ.get('ECHO_LLM_CTX', '8192'))
    try:
        model = Llama(
            model_path=model_path,
            n_ctx=ctx,
            n_threads=_llama_thread_count(),
            n_threads_batch=_llama_batch_thread_count(),
            verbose=False,
        )
    except Exception:
        if ctx <= 4096:
            raise
        model = Llama(
            model_path=model_path,
            n_ctx=4096,
            n_threads=_llama_thread_count(),
            n_threads_batch=_llama_batch_thread_count(),
            verbose=False,
        )
    grammar = None
    try:
        from llama_cpp import LlamaGrammar

        grammar = LlamaGrammar.from_string(_RESPONSE_GRAMMAR)
    except Exception as exc:
        print(f"JSON grammar unavailable; using instructed JSON output: {exc}", file=sys.stderr, flush=True)
    model_lock = threading.Lock()
    print(json.dumps({'ready': True}), flush=True)
    try:
        for line in sys.stdin:
            try:
                request = json.loads(line)
                if request.get('require_json_grammar') and grammar is None:
                    print(json.dumps({
                        'error': 'The local model worker could not load its JSON grammar.',
                        'error_code': 'grammar_unavailable',
                    }), flush=True)
                    continue
                with model_lock:
                    text, metrics = _generate_loaded(
                        model,
                        str(request.get('prompt', '')),
                        int(request.get('max_tokens', 256)),
                        float(request.get('temperature', 0.7)),
                        grammar if request.get('json_mode', True) else None,
                        request.get('deadline_seconds'),
                    )
                print(json.dumps({'text': text or '', 'metrics': metrics}), flush=True)
            except Exception as exc:
                print(json.dumps({'error': str(exc)}), flush=True)
    finally:
        try:
            model.close()
        except Exception:
            pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--model', required=True)
    p.add_argument('--max_tokens', type=int, default=256)
    p.add_argument('--temperature', type=float, default=0.7)
    p.add_argument('--serve', action='store_true')
    args = p.parse_args()

    if args.serve:
        serve(args.model)
        return 0

    prompt = sys.stdin.read() or ''

    # Try llama_cpp binding first (always attempt delayed import)
    text, err_llama = try_llama(args.model, prompt, args.max_tokens, args.temperature)
    if text:
        print(json.dumps({'text': text}))
        return 0

    # Optionally try Ollama only if enabled via env var to avoid silent fallbacks
    allow_ollama = os.environ.get('ECHO_ALLOW_OLLAMA', '0') == '1'
    err_ollama = None
    if allow_ollama:
        text, err_ollama = try_ollama(args.model, prompt, args.max_tokens, args.temperature)
        if text:
            print(json.dumps({'text': text}))
            return 0

    # Report combined errors for diagnostics
    final_err = err_llama or err_ollama or 'No model available'
    print(json.dumps({'error': final_err}))
    return 2


if __name__ == '__main__':
    try:
        rc = main()
        sys.exit(rc)
    except Exception as e:
        print(json.dumps({'error': str(e)}))
        sys.exit(3)
