#!/usr/bin/env python3
"""Background image & animation worker: processes JSON job files in data/image_jobs.

Features:
- Fast CPU Text-to-Image & Img2Img (DPMSolverMultistep + Karras sigmas, 10 threads)
- Automatic NSFW false-positive blackout bypass
- Echo Starlite identity anchoring & portrait auto-sizing (512x768 for full-body)
- Iterative refinement chaining via 'refine': True or 'init_image'
- Auto-Animate mode: triggers AnimateDiff-Lightning 4-step GIF generation when
  'mode': 'animate' is set OR when motion keywords appear in the prompt.
"""
import time
import json
import os
import re
import uuid
import traceback
from pathlib import Path

JOBS_DIR = Path(__file__).parent / 'data' / 'image_jobs'
OUT_DIR = Path(__file__).parent / 'data' / 'echo_images'
LAST_GEN_META = OUT_DIR / 'last_generated.json'
JOBS_DIR.mkdir(parents=True, exist_ok=True)
OUT_DIR.mkdir(parents=True, exist_ok=True)

PIPELINE = None
IMG2IMG_PIPELINE = None
ANIM_PIPELINE = None
MODEL_ID = os.environ.get('IMAGE_LOCAL_MODEL', 'runwayml/stable-diffusion-v1-5')
REF_IMAGE_PATH = OUT_DIR / 'echo_reference.png'

_STYLE_SUFFIXES = {
    'photorealistic': ', photorealistic, hyperrealistic, 8k uhd, sharp focus, dslr photography, highly detailed, natural skin texture',
    'illustration':   ', illustration, artistic, detailed painting, vibrant colors, smooth linework, intricate details',
    'digital-art':    ', digital art, concept art, vivid colors, artstation, trending, cinematic lighting, crisp detail',
}

_ECHO_IDENTITY = (
    "Echo Starlite, a 26-year-old woman with cascading wavy auburn-red hair, "
    "emerald-green eyes, light freckles, and warm golden-tan skin, "
)

_DEFAULT_NEGATIVE_PROMPT = (
    "blurry, low quality, deformed, ugly, bad anatomy, twisted neck, contorted body, "
    "bent legs, extra limbs, missing limbs, mutated hands, fused fingers, disfigured, "
    "poorly drawn face, asymmetric eyes, blonde hair, black hair, watermark, text, signature"
)

_FULL_BODY_KEYWORDS = (
    'full body', 'full-body', 'head to toe', 'standing', 'walking', 'legs', 'shoes', 'boots', 'dress', 'outfit'
)

_ECHO_KEYWORDS = ('echo', 'woman', 'redhead', 'auburn', 'portrait', 'selfie', 'girl')

_MOTION_TRIGGER = re.compile(
    r"\b(?:animat(?:e|ed|ing|ion)|gif|video|motion|moving|waving|blinking|wink(?:ing)?|"
    r"dancing|swaying|wind\s+blowing|hair\s+blowing|flickering|flowing\s+water)\b",
    re.IGNORECASE,
)

def _build_prompt(job: dict) -> str:
    """Return the prompt with Echo's identity anchor (when relevant) and style suffix."""
    base = (job.get('prompt') or '').strip()
    style = (job.get('style') or '').strip().lower()
    lower = base.lower()

    if any(k in lower for k in ('echo', 'selfie', 'me ')) and 'auburn' not in lower:
        base = _ECHO_IDENTITY + base

    suffix = _STYLE_SUFFIXES.get(style, '')
    return base + suffix

def _is_animation_job(job: dict) -> bool:
    """Return True if explicitly requested or if the prompt asks for movement."""
    if str(job.get('mode') or '').strip().lower() == 'animate':
        return True
    raw_prompt = str(job.get('prompt') or '')
    return bool(_MOTION_TRIGGER.search(raw_prompt))

def _resolve_dimensions(job: dict, prompt: str) -> tuple[int, int]:
    """Use requested size, or switch 512x512 to 512x768 portrait if full-body is requested."""
    size = str(job.get('size') or '512x512')
    parts = size.lower().split('x')
    try:
        width, height = int(parts[0]), int(parts[1])
    except Exception:
        width, height = 512, 512

    if width == 512 and height == 512 and any(k in prompt.lower() for k in _FULL_BODY_KEYWORDS):
        height = 768
    return width, height

def _save_last_generated(rel_path: str, prompt: str) -> None:
    """Record the latest generated image so subsequent refinement jobs can chain off it."""
    try:
        LAST_GEN_META.write_text(
            json.dumps({'path': rel_path, 'prompt': prompt, 'timestamp': time.time()}),
            encoding='utf-8'
        )
    except Exception:
        pass

def _resolve_init_image(job: dict, prompt: str) -> tuple[Path | None, float]:
    """Determine whether to chain off a previous image, use echo_reference.png, or run txt2img."""
    repo_root = Path(__file__).parent

    explicit_init = job.get('init_image')
    if explicit_init:
        candidate = Path(explicit_init)
        if not candidate.is_absolute():
            candidate = repo_root / candidate
        if candidate.is_file():
            strength = float(job.get('strength') or os.environ.get('ECHO_REFINE_STRENGTH', '0.60'))
            return candidate, strength

    if job.get('refine') and LAST_GEN_META.is_file():
        try:
            meta = json.loads(LAST_GEN_META.read_text(encoding='utf-8'))
            last_path = repo_root / str(meta.get('path', ''))
            if last_path.is_file():
                strength = float(job.get('strength') or os.environ.get('ECHO_REFINE_STRENGTH', '0.60'))
                return last_path, strength
        except Exception:
            pass

    use_ref = REF_IMAGE_PATH.is_file() and any(k in prompt.lower() for k in _ECHO_KEYWORDS)
    if use_ref:
        strength = float(job.get('strength') or os.environ.get('ECHO_IMG2IMG_STRENGTH', '0.82'))
        return REF_IMAGE_PATH, strength

    return None, 0.0

def load_pipeline():
    global PIPELINE
    if PIPELINE is not None:
        return PIPELINE
    try:
        import sys
        repo_dir = Path(__file__).resolve().parent
        removed = False
        repo_str = str(repo_dir)
        if repo_str in sys.path:
            try:
                sys.path.remove(repo_str)
                removed = True
            except Exception:
                removed = False

        try:
            import torch
            from diffusers import StableDiffusionPipeline, DPMSolverMultistepScheduler
            threads = int(os.environ.get('ECHO_IMG_THREADS', '10'))
            torch.set_num_threads(threads)
            print('Loading pipeline:', MODEL_ID)
            PIPELINE = StableDiffusionPipeline.from_pretrained(
                MODEL_ID,
                torch_dtype=torch.float32,
                safety_checker=None,
                requires_safety_checker=False
            )
            PIPELINE.scheduler = DPMSolverMultistepScheduler.from_config(
                PIPELINE.scheduler.config, use_karras_sigmas=True
            )
            return PIPELINE
        finally:
            if removed:
                try:
                    sys.path.insert(0, repo_str)
                except Exception:
                    pass
    except Exception as e:
        try:
            tb = traceback.format_exc()
            errdir = Path(__file__).parent / 'data' / 'backups'
            errdir.mkdir(parents=True, exist_ok=True)
            errfile = errdir / 'pipeline_error.log'
            with errfile.open('a', encoding='utf-8') as fh:
                fh.write(f"--- {time.ctime()} ---\n")
                fh.write(tb)
                fh.write('\n')
        except Exception:
            pass
        print('Failed to load pipeline:', e)
        PIPELINE = None
        return None

def load_anim_pipeline():
    global ANIM_PIPELINE
    if ANIM_PIPELINE is not None:
        return ANIM_PIPELINE
    import torch
    from diffusers import AnimateDiffPipeline, MotionAdapter, EulerDiscreteScheduler
    from huggingface_hub import hf_hub_download
    from safetensors.torch import load_file

    threads = int(os.environ.get('ECHO_IMG_THREADS', '10'))
    torch.set_num_threads(threads)

    repo = "ByteDance/AnimateDiff-Lightning"
    ckpt = "animatediff_lightning_4step_diffusers.safetensors"
    print("Loading AnimateDiff-Lightning 4-step motion adapter...")
    adapter = MotionAdapter().to("cpu", torch.float32)
    adapter.load_state_dict(load_file(hf_hub_download(repo, ckpt), device="cpu"))
    pipe = AnimateDiffPipeline.from_pretrained(
        MODEL_ID,
        motion_adapter=adapter,
        torch_dtype=torch.float32,
        safety_checker=None,
        requires_safety_checker=False
    ).to("cpu")
    pipe.scheduler = EulerDiscreteScheduler.from_config(
        pipe.scheduler.config, timestep_spacing="trailing", beta_schedule="linear"
    )
    pipe.enable_attention_slicing()
    ANIM_PIPELINE = pipe
    return ANIM_PIPELINE

def process_job(job_path: Path):
    try:
        job = json.loads(job_path.read_text(encoding='utf-8'))
    except Exception as e:
        print('Invalid job file, skipping:', job_path, e)
        return
    job_id = job.get('id')
    try:
        job['status'] = 'running'
        job['progress'] = 5
        job_path.write_text(json.dumps(job), encoding='utf-8')

        if _is_animation_job(job):
            from diffusers.utils import export_to_gif
            anim_pipe = load_anim_pipeline()
            job['progress'] = 25
            job_path.write_text(json.dumps(job), encoding='utf-8')
            prompt = _build_prompt(job)
            anim_steps = int(os.environ.get('ECHO_ANIM_STEPS', '4'))
            anim_frames = int(os.environ.get('ECHO_ANIM_FRAMES', '12'))
            anim_size = int(os.environ.get('ECHO_ANIM_SIZE', '384'))

            def _anim_cb(step, timestep, latents):
                try:
                    pct = 30 + int((step / max(1, anim_steps)) * 60)
                    job['progress'] = min(95, pct)
                    job_path.write_text(json.dumps(job), encoding='utf-8')
                except Exception:
                    pass

            try:
                out = anim_pipe(
                    prompt=prompt,
                    negative_prompt=_DEFAULT_NEGATIVE_PROMPT,
                    num_frames=anim_frames,
                    height=anim_size,
                    width=anim_size,
                    guidance_scale=1.0,
                    num_inference_steps=anim_steps,
                    callback=_anim_cb,
                    callback_steps=1,
                )
            except TypeError:
                out = anim_pipe(
                    prompt=prompt,
                    negative_prompt=_DEFAULT_NEGATIVE_PROMPT,
                    num_frames=anim_frames,
                    height=anim_size,
                    width=anim_size,
                    guidance_scale=1.0,
                    num_inference_steps=anim_steps,
                )
            frames = out.frames[0]
            fname = f"anim_{int(time.time()*1000)}_{uuid.uuid4().hex}.gif"
            fpath = OUT_DIR / fname
            export_to_gif(frames, str(fpath), fps=8)
            rel = fpath.relative_to(Path(__file__).parent).as_posix()
            job['path'] = rel
            job['progress'] = 100
            job['status'] = 'done'
            job_path.write_text(json.dumps(job), encoding='utf-8')
            print('Animation job done:', job_id, '->', rel)
            return

        pipe = load_pipeline()
        if pipe is None:
            from PIL import Image, ImageDraw, ImageFont
            import textwrap
            prompt_text = _build_prompt(job)
            w, h = _resolve_dimensions(job, prompt_text)
            img = Image.new('RGB', (w, h), color=(30, 20, 50))
            draw = ImageDraw.Draw(img)
            for y in range(h):
                r = int(20 + (y / h) * 40)
                g = int(10 + (y / h) * 20)
                b = int(50 + (y / h) * 60)
                draw.line([(0, y), (w, y)], fill=(r, g, b))
            draw.rectangle([4, 4, w - 5, h - 5], outline=(150, 100, 220), width=3)
            try:
                font_title = ImageFont.truetype('arial.ttf', 22)
                font_body = ImageFont.truetype('arial.ttf', 16)
            except Exception:
                font_title = ImageFont.load_default()
                font_body = font_title
            draw.text((w // 2, 30), 'Echo Image Preview', font=font_title, fill=(220, 200, 255), anchor='mm')
            draw.text((w // 2, 60), '(diffusers not installed - placeholder)', font=font_body, fill=(160, 140, 200), anchor='mm')
            lines = textwrap.wrap(prompt_text, width=max(20, w // 10))
            y_pos = h // 2 - len(lines) * 18
            for line in lines:
                draw.text((w // 2, y_pos), line, font=font_body, fill=(255, 240, 255), anchor='mm')
                y_pos += 28
            fname = f"img_{int(time.time()*1000)}_{uuid.uuid4().hex}.png"
            fpath = OUT_DIR / fname
            img.save(str(fpath))
            rel = fpath.relative_to(Path(__file__).parent).as_posix()
            job['path'] = rel
            job['progress'] = 100
            job['status'] = 'done'
            job_path.write_text(json.dumps(job), encoding='utf-8')
            return

        job['progress'] = 15
        prompt = _build_prompt(job)
        neg = job.get('negative_prompt') or _DEFAULT_NEGATIVE_PROMPT
        width, height = _resolve_dimensions(job, prompt)
        num_steps = int(os.environ.get('ECHO_IMG_STEPS', '18'))
        guidance = float(job.get('guidance_scale') or os.environ.get('ECHO_IMG_GUIDANCE', '7.5'))

        def _cb(step, timestep, latents):
            try:
                pct = 30 + int((step / max(1, num_steps)) * 60)
                job['progress'] = min(95, pct)
                job_path.write_text(json.dumps(job), encoding='utf-8')
            except Exception:
                pass

        global IMG2IMG_PIPELINE
        init_path, strength = _resolve_init_image(job, prompt)

        if init_path is not None:
            try:
                from PIL import Image as _PILImage
                from diffusers import StableDiffusionImg2ImgPipeline
                if IMG2IMG_PIPELINE is None:
                    IMG2IMG_PIPELINE = StableDiffusionImg2ImgPipeline.from_pipe(pipe)
                init_img = _PILImage.open(init_path).convert('RGB').resize((width, height))
                try:
                    out = IMG2IMG_PIPELINE(
                        prompt=prompt, negative_prompt=neg, image=init_img, strength=strength,
                        guidance_scale=guidance, num_inference_steps=num_steps,
                        callback=_cb, callback_steps=1
                    )
                except TypeError:
                    out = IMG2IMG_PIPELINE(
                        prompt=prompt, negative_prompt=neg, image=init_img, strength=strength,
                        guidance_scale=guidance, num_inference_steps=num_steps
                    )
            except Exception as ref_err:
                print('Img2img fallback to txt2img:', ref_err)
                out = pipe(
                    prompt, negative_prompt=neg, height=height, width=width,
                    guidance_scale=guidance, num_inference_steps=num_steps
                )
        else:
            try:
                out = pipe(
                    prompt, negative_prompt=neg, height=height, width=width,
                    guidance_scale=guidance, num_inference_steps=num_steps,
                    callback=_cb, callback_steps=1
                )
            except TypeError:
                out = pipe(
                    prompt, negative_prompt=neg, height=height, width=width,
                    guidance_scale=guidance, num_inference_steps=num_steps
                )

        image = out.images[0]
        fname = f"img_{int(time.time()*1000)}_{uuid.uuid4().hex}.png"
        fpath = OUT_DIR / fname
        image.save(str(fpath))
        rel = fpath.relative_to(Path(__file__).parent).as_posix()
        _save_last_generated(rel, prompt)
        job['path'] = rel
        job['progress'] = 100
        job['status'] = 'done'
        job_path.write_text(json.dumps(job), encoding='utf-8')
        print('Job done:', job_id, '->', rel)
    except Exception as e:
        print('Job error', job_id, e)
        job['status'] = 'error'
        job['error'] = str(e) + '\n' + traceback.format_exc()
        try:
            job_path.write_text(json.dumps(job), encoding='utf-8')
        except Exception:
            pass

def main():
    print('Starting image worker, watching', JOBS_DIR)
    try:
        while True:
            try:
                try:
                    hb = Path(__file__).parent / 'data' / 'backups' / 'worker_heartbeat.log'
                    hb.parent.mkdir(parents=True, exist_ok=True)
                    with hb.open('a', encoding='utf-8') as fh:
                        fh.write(time.ctime() + '\n')
                except Exception:
                    pass

                for p in sorted(JOBS_DIR.glob('*.json')):
                    try:
                        j = json.loads(p.read_text(encoding='utf-8'))
                    except Exception:
                        continue
                    status = j.get('status')
                    if status in (None, 'queued', 'pending', 'claimed'):
                        j['status'] = 'claimed'
                        p.write_text(json.dumps(j), encoding='utf-8')
                        process_job(p)
                time.sleep(2)
            except KeyboardInterrupt:
                break
            except Exception as e:
                print('Worker loop error:', e)
                time.sleep(5)
    except KeyboardInterrupt:
        print('Worker interrupted')

if __name__ == '__main__':
    main()
