"""Generate the two BMP wizard images Inno Setup expects.

Produces:
  installer/wizard_left.bmp   164x314 — left sidebar on welcome/finish pages
  installer/wizard_small.bmp  55x58   — top-right of inner pages
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).parent

# ---- Color palette (JARVIS-style: dark navy + cyan accent) ----
BG = (10, 15, 28)          # near-black navy
ACCENT = (125, 211, 252)   # cyan-300
GOLD = (251, 191, 36)      # zasbiz reply color
MUTED = (100, 116, 139)    # slate


def _font(size: int) -> ImageFont.FreeTypeFont:
    # Try common Windows fonts; fall back to default if missing.
    for name in ("segoeuib.ttf", "segoeui.ttf", "arialbd.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_wizard_left(path: Path) -> None:
    w, h = 164, 314
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)

    # Soft gradient bottom-to-top for depth (cheap manual gradient)
    for y in range(h):
        t = y / h
        r = int(BG[0] * (1 - t) + 18 * t)
        g = int(BG[1] * (1 - t) + 24 * t)
        b = int(BG[2] * (1 - t) + 40 * t)
        d.line([(0, y), (w, y)], fill=(r, g, b))

    # Big circular Z mark
    cx, cy, r = w // 2, h // 2 - 20, 38
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ACCENT, width=3)
    z_font = _font(50)
    bbox = d.textbbox((0, 0), "Z", font=z_font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1]), "Z", font=z_font, fill=GOLD)

    # Wordmark
    wm = _font(24)
    d.text((w // 2 - 42, cy + r + 16), "ZASBIZ", font=wm, fill=ACCENT)

    # Tagline
    tag = _font(11)
    d.text((10, h - 30), "personal AI", font=tag, fill=MUTED)
    d.text((10, h - 16), "for Sir", font=tag, fill=MUTED)

    img.save(path, format="BMP")


def make_wizard_small(path: Path) -> None:
    w, h = 55, 58
    img = Image.new("RGB", (w, h), BG)
    d = ImageDraw.Draw(img)
    cx, cy, r = w // 2, h // 2, 22
    d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ACCENT, width=2)
    z = _font(28)
    bbox = d.textbbox((0, 0), "Z", font=z)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    d.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1]), "Z", font=z, fill=GOLD)
    img.save(path, format="BMP")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    make_wizard_left(OUT / "wizard_left.bmp")
    make_wizard_small(OUT / "wizard_small.bmp")
    print(f"wrote {OUT/'wizard_left.bmp'}")
    print(f"wrote {OUT/'wizard_small.bmp'}")
