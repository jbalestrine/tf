#!/usr/bin/env python3
"""Safely back up and patch masterchief/ai/engine.py and main.py for Qwen-VL vision."""
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parent
ENGINE_PATH = ROOT / "masterchief" / "ai" / "engine.py"
MAIN_PATH = ROOT / "main.py"


def backup_file(path: Path) -> None:
    bak = path.with_suffix(path.suffix + ".bak")
    shutil.copy2(path, bak)
    print(f"[BACKUP] {path.name} -> {bak.name}")


def replace_once(text: str, old: str, new: str, label: str) -> str:
    if new in text:
        print(f"[SKIP] {label} (already applied)")
        return text
    count = text.count(old)
    if count != 1:
        raise RuntimeError(f"Expected 1 match for {label}, found {count}")
    print(f"[OK]   {label}")
    return text.replace(old, new, 1)


def patch_engine() -> None:
    if not ENGINE_PATH.is_file():
        raise FileNotFoundError(f"Missing {ENGINE_PATH}")
    backup_file(ENGINE_PATH)
    src = ENGINE_PATH.read_text(encoding="utf-8")

    # 1. Add images parameter to _PersistentLlamaWorker.generate
    src = replace_once(
        src,
        """    def generate(
        self,
        prompt: str,
        max_tokens: int,
        temperature: float,
        json_mode: bool = True,
        timeout: int | None = None,
        require_json_grammar: bool = False,
    ) -> str | None:""",
        """    def generate(
        self,
        prompt: str,
        max_tokens: int,
        temperature: float,
        json_mode: bool = True,
        timeout: int | None = None,
        require_json_grammar: bool = False,
        images: list[str] | None = None,
    ) -> str | None:""",
        "engine.py: _PersistentLlamaWorker.generate signature",
    )

    src = replace_once(
        src,
        """            process.stdin.write(json.dumps({
                "prompt": prompt,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "json_mode": json_mode,
                "require_json_grammar": require_json_grammar,
            }) + "\\n")""",
        """            process.stdin.write(json.dumps({
                "prompt": prompt,
                "max_tokens": max_tokens,
                "temperature": temperature,
                "json_mode": json_mode,
                "require_json_grammar": require_json_grammar,
                **({"images": images} if images else {}),
            }) + "\\n")""",
        "engine.py: pass images in worker stdin JSON",
    )

    # 2. Track per-session images on EchoAIEngine
    src = replace_once(
        src,
        """        self._llama_worker: _PersistentLlamaWorker | None = None
        self._last_model_error: str | None = None""",
        """        self._llama_worker: _PersistentLlamaWorker | None = None
        self._last_model_error: str | None = None
        self._session_images: dict[str, str] = {}""",
        "engine.py: EchoAIEngine._session_images init",
    )

    src = replace_once(
        src,
        """    def warmup(self) -> bool:""",
        """    def set_session_image(self, session_id: str, image_path: str) -> None:
        if session_id and image_path and Path(image_path).is_file():
            self._session_images[str(session_id)[:128]] = str(Path(image_path).resolve())

    def get_session_images(self, session_id: str) -> list[str]:
        imgs: list[str] = []
        active = self._session_images.get(str(session_id)[:128])
        if active and Path(active).is_file():
            imgs.append(active)
        ref = self.root_dir / "data" / "echo_images" / "echo_reference.png"
        if ref.is_file():
            ref_str = str(ref.resolve())
            if ref_str not in imgs:
                imgs.append(ref_str)
        return imgs

    def warmup(self) -> bool:""",
        "engine.py: EchoAIEngine.set_session_image / get_session_images",
    )

    # 3. Pass active session image on step 0 of respond()
    src = replace_once(
        src,
        """        with self.inference_lock:
            response = ""
            seen_calls: set[str] = set()
            for step in range(min(5, max(1, int(max_tool_steps)))):
                response = self._generate(context, temperature, max_tokens=max_tokens)""",
        """        session_imgs = self.get_session_images(session_id)
        with self.inference_lock:
            response = ""
            seen_calls: set[str] = set()
            for step in range(min(5, max(1, int(max_tool_steps)))):
                step_imgs = session_imgs if (step == 0 and session_imgs) else None
                response = self._generate(context, temperature, max_tokens=max_tokens, images=step_imgs)""",
        "engine.py: pass session_imgs into self._generate",
    )

    # 4. Forward images in _generate -> _llama_worker.generate
    src = replace_once(
        src,
        """        model_path: str | None = None,
        json_mode: bool = True,
        timeout: int | None = None,
        require_json_grammar: bool = False,
    ) -> str | None:""",
        """        model_path: str | None = None,
        json_mode: bool = True,
        timeout: int | None = None,
        require_json_grammar: bool = False,
        images: list[str] | None = None,
    ) -> str | None:""",
        "engine.py: _generate signature",
    )

    src = replace_once(
        src,
        """            return self._llama_worker.generate(
                prompt,
                max_tokens,
                temperature,
                json_mode=json_mode,
                timeout=request_timeout,
                **({"require_json_grammar": True} if require_json_grammar else {}),
            )""",
        """            return self._llama_worker.generate(
                prompt,
                max_tokens,
                temperature,
                json_mode=json_mode,
                timeout=request_timeout,
                images=images,
                **({"require_json_grammar": True} if require_json_grammar else {}),
            )""",
        "engine.py: forward images to _llama_worker.generate",
    )

    ENGINE_PATH.write_text(src, encoding="utf-8")


def patch_main() -> None:
    if not MAIN_PATH.is_file():
        raise FileNotFoundError(f"Missing {MAIN_PATH}")
    backup_file(MAIN_PATH)
    src = MAIN_PATH.read_text(encoding="utf-8")

    # 1. Update Echo self-portrait prompt to match custom auburn-redhead appearance bio
    old_prompt = """    prompt = ('An illustration of Echo Starlite, the AI assistant persona (Echo, she/her), '
              'a beautiful angel with large soft purple wings, '
              'gentle face, soft smile, silver hair, glowing violet eyes, '
              'golden halo, crescent moon symbol, ethereal purple and blue glow, '
              'floating in a night sky with stars, digital art, fantasy illustration')"""

    new_prompt = """    base_look = (
        "portrait photo of a captivating woman in her mid-20s, cascading auburn-red hair, "
        "luminous golden-tan skin, sculpted cheekbones, toned silhouette, magnetic gaze, "
        "soft natural daylight, realistic editorial photography"
    )
    prompt = f"{base_look}, scene: {message}"
    """

    src = replace_once(src, old_prompt, new_prompt, "main.py: _ach_handle_echo_image portrait prompt")

    # 2. Register every generated image with EchoAIEngine so Qwen3-VL sees it on next turn
    old_save = """            image.save(str(fpath))"""
    new_save = """            image.save(str(fpath))
            try:
                from masterchief.ai.engine import get_ai_engine
                get_ai_engine(app.root_path).set_session_image(str(session_id), str(fpath))
            except Exception:
                pass"""

    src = replace_once(src, old_save, new_save, "main.py: api_echo_generate_image session image hook")

    MAIN_PATH.write_text(src, encoding="utf-8")


if __name__ == "__main__":
    try:
        patch_engine()
        patch_main()
        print("\nAll patches applied successfully! Restart `python main.py` to activate.")
    except Exception as exc:
        print(f"\n[ERROR] Patch aborted: {exc}", file=sys.stderr)
        sys.exit(1)


