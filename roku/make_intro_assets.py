"""
Generate the MasterChief Cinema intro assets (glitch logo layers, overlays, launch splash and sound).
Run from the repository root: python roku/make_intro_assets.py
The sound is synthesized here, so it is original and needs no license.
"""
import math
import random
import struct
import wave
from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent
IMAGES = ROOT / "images"
SOUNDS = ROOT / "sounds"

# Keep in sync with IntroSplash.xml: the logo is drawn at this size and position.
LOGO_W, LOGO_H = 300, 218
LOGO_X, LOGO_Y = (1280 - LOGO_W) // 2, 196
GLOW_PAD = 48
SPLASH_LOGO_OPACITY = 0.55
BG = (13, 17, 23)
RATE = 22050
LENGTH = 4.2


def make_logo_layers():
    source = Image.open(IMAGES / "cinema_logo.png").convert("RGBA")
    logo = source.crop(source.getbbox()).resize((LOGO_W, LOGO_H), Image.LANCZOS)
    logo = logo.filter(ImageFilter.UnsharpMask(radius=2, percent=80, threshold=2))
    logo.save(IMAGES / "intro_logo.png", optimize=True)
    mask = Image.new("RGBA", logo.size, (255, 255, 255, 0))
    mask.putalpha(logo.getchannel("A"))
    mask.save(IMAGES / "intro_logo_mask.png", optimize=True)
    glow = Image.new("RGBA", (LOGO_W + 2 * GLOW_PAD, LOGO_H + 2 * GLOW_PAD), (255, 255, 255, 0))
    glow.paste(mask, (GLOW_PAD, GLOW_PAD), mask)
    glow = glow.filter(ImageFilter.GaussianBlur(18))
    glow.putalpha(glow.getchannel("A").point(lambda a: min(255, a * 2)))
    glow.save(IMAGES / "intro_glow.png", optimize=True)
    return logo


def make_overlays():
    lines = Image.new("RGBA", (1280, 720), (0, 0, 0, 0))
    for y in range(0, 720, 3):
        for x in range(1280):
            lines.putpixel((x, y), (0, 0, 0, 90))
    lines.save(IMAGES / "intro_scanlines.png", optimize=True)
    rng = random.Random(7)
    noise = Image.new("L", (320, 180))
    noise.putdata([rng.randrange(256) for _ in range(320 * 180)])
    noise.save(IMAGES / "intro_noise.png", optimize=True)
    return lines


def make_splash(logo, lines):
    splash = Image.new("RGBA", (1280, 720), BG + (255,))
    faded = logo.copy()
    faded.putalpha(logo.getchannel("A").point(lambda a: int(a * SPLASH_LOGO_OPACITY)))
    splash.alpha_composite(faded, (LOGO_X, LOGO_Y))
    splash.alpha_composite(lines)
    splash.convert("RGB").save(IMAGES / "splash_hd.png", optimize=True)


def make_sound():
    rng = random.Random(42)
    total = int(RATE * LENGTH)
    out = [0.0] * total

    def add(start, seconds, fn):
        first = int(start * RATE)
        for i in range(int(seconds * RATE)):
            if first + i < total:
                out[first + i] += fn(i / RATE)

    # Low mains hum under the whole intro, swelling slightly and fading at the end.
    add(0.0, LENGTH, lambda t: 0.035 * min(1, t / 0.3) * min(1, (LENGTH - t) / 0.8)
        * (math.sin(2 * math.pi * 60 * t) + 0.5 * math.sin(2 * math.pi * 120 * t)))

    def static_burst(start, seconds, level):
        held = [0.0]
        def fn(t):
            if rng.random() < 0.18:
                held[0] = rng.uniform(-1, 1)
            gate = 1.0 if int(t * 90) % 3 else 0.25
            return level * held[0] * gate * min(1, (seconds - t) / 0.04)
        add(start, seconds, fn)

    def blip(start, freq, seconds=0.035, level=0.22):
        add(start, seconds, lambda t: level * (1 if math.sin(2 * math.pi * freq * t) > 0 else -1)
            * (1 - t / seconds))

    # Glitch 1: the logo tears apart.
    static_burst(0.25, 0.32, 0.55)
    # Chaos: crackle and data chirps while the slices jitter.
    for _ in range(14):
        blip(rng.uniform(0.55, 1.22), rng.choice([880, 1320, 1760, 2349, 2960]))
    for _ in range(5):
        static_burst(rng.uniform(0.6, 1.15), rng.uniform(0.03, 0.07), 0.35)
    # Rising whoosh into the snap.
    lp = [0.0]
    def whoosh(t):
        lp[0] += (rng.uniform(-1, 1) - lp[0]) * (0.02 + 0.25 * t / 0.32)
        return 0.6 * lp[0] * (t / 0.32) ** 2
    add(0.98, 0.32, whoosh)

    # The snap: deep impact with a pitch drop and a bright transient.
    def impact(t):
        phase = 2 * math.pi * (38 * t + 72 * (1 - math.exp(-t * 9)) / 9)
        body = math.sin(phase) * math.exp(-t * 2.6)
        click = rng.uniform(-1, 1) * math.exp(-t * 60)
        return 0.85 * body + 0.35 * click
    add(1.30, 1.6, impact)

    # Shimmer pad while the title decodes.
    def pad(t):
        env = min(1, t / 0.5) * min(1, (2.3 - t) / 0.9)
        return 0.07 * env * sum(math.sin(2 * math.pi * f * t) for f in (220, 330.6, 440.8, 661.2))
    add(1.4, 2.3, pad)
    # Data ticks as letters lock in.
    for k in range(18):
        add(1.5 + k * 0.055, 0.012, lambda t: 0.25 * math.sin(2 * math.pi * 3200 * t) * (1 - t / 0.012))

    # Glitch 2: a short hit before the fade.
    static_burst(2.78, 0.16, 0.45)
    blip(2.80, 1760, 0.06, 0.25)
    blip(2.88, 880, 0.05, 0.2)

    peak = max(abs(v) for v in out) or 1
    frames = b"".join(struct.pack("<h", int(32000 * v / peak)) for v in out)
    SOUNDS.mkdir(exist_ok=True)
    with wave.open(str(SOUNDS / "intro.wav"), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes(frames)


if __name__ == "__main__":
    logo_image = make_logo_layers()
    scanlines = make_overlays()
    make_splash(logo_image, scanlines)
    make_sound()
    print("Intro assets written to", IMAGES, "and", SOUNDS)
