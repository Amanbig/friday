"""Generates packaging/icon.png (512x512): the HUD's arc reactor on a dark rounded square.

    uv run python packaging/make_icon.py
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

S = 1024  # drawn at 2x, then downsampled for smooth edges
C = S // 2
ACCENT = (58, 141, 255)


def circle(draw, r, **kw):
    draw.ellipse((C - r, C - r, C + r, C + r), **kw)


def main() -> None:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, S - 1, S - 1), radius=S // 5, fill=(8, 16, 30, 255))

    glow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    g = ImageDraw.Draw(glow)
    circle(g, 330, fill=(*ACCENT, 120))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(90)))
    d = ImageDraw.Draw(img)

    circle(d, 440, outline=(*ACCENT, 110), width=4)
    for i in range(72):  # tick dial
        a = math.radians(i * 5)
        long_tick = i % 6 == 0
        r1, r2 = 440, 440 - (34 if long_tick else 16)
        d.line((C + math.cos(a) * r1, C + math.sin(a) * r1, C + math.cos(a) * r2, C + math.sin(a) * r2),
               fill=(*ACCENT, 255 if long_tick else 130), width=7 if long_tick else 3)
    for start in (10, 130, 250):  # segmented ring
        d.arc((C - 380, C - 380, C + 380, C + 380), start, start + 78, fill=(*ACCENT, 255), width=22)
    for start in (20, 200):
        d.arc((C - 215, C - 215, C + 215, C + 215), start, start + 65, fill=(*ACCENT, 230), width=12)
    circle(d, 150, outline=(*ACCENT, 255), width=10, fill=(*ACCENT, 90))
    circle(d, 80, fill=(235, 245, 255, 255))

    out = Path(__file__).with_name("icon.png")
    icon = img.resize((512, 512), Image.LANCZOS)
    icon.save(out)
    icon.save(out.with_suffix(".ico"), sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)])
    print("wrote", out, "and", out.with_suffix(".ico"))


if __name__ == "__main__":
    main()
