"""Generate the Zasbiz multi-size .ico file used by:
  - the desktop chat window  (zasbiz/ui/app.py)
  - desktop / start-menu shortcuts (post_install.ps1)
  - the installer .exe itself (installer.iss SetupIconFile)

Output: zasbiz/ui/zasbiz.ico (with 16/24/32/48/64/128/256 sizes packed in)
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent.parent / "zasbiz" / "ui" / "zasbiz.ico"

BG = (10, 15, 28, 255)
RING = (125, 211, 252, 255)        # cyan-300
RING_GLOW = (125, 211, 252, 80)    # cyan glow
GOLD = (251, 191, 36, 255)         # zasbiz reply gold


def _font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _make(size: int) -> Image.Image:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))

    # Rounded-square dark background card
    card = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    margin = max(1, size // 16)
    radius = max(2, size // 6)
    cd.rounded_rectangle(
        [margin, margin, size - margin, size - margin],
        radius=radius,
        fill=BG,
    )
    img.alpha_composite(card)

    d = ImageDraw.Draw(img)

    # Subtle outer ring (the JARVIS halo)
    ring_pad = max(2, size // 8)
    ring_w = max(1, size // 32)
    # Glow first (drawn larger then blurred)
    glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        [ring_pad - ring_w, ring_pad - ring_w, size - ring_pad + ring_w, size - ring_pad + ring_w],
        outline=RING_GLOW,
        width=max(2, ring_w * 2),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=size / 32))
    img.alpha_composite(glow)
    d.ellipse(
        [ring_pad, ring_pad, size - ring_pad, size - ring_pad],
        outline=RING,
        width=ring_w,
    )

    # Bold gold "Z" centered
    z_size = int(size * 0.55)
    z_font = _font(z_size)
    z_text = "Z"
    bbox = d.textbbox((0, 0), z_text, font=z_font, anchor="lt")
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    cx = size / 2 - tw / 2 - bbox[0]
    cy = size / 2 - th / 2 - bbox[1]
    d.text((cx, cy), z_text, font=z_font, fill=GOLD)

    return img


def main() -> int:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    sizes = [16, 24, 32, 48, 64, 128, 256]
    base = _make(256)
    images = [_make(s) for s in sizes]
    # Pillow needs the largest first when packing into .ico
    images.sort(key=lambda im: -im.size[0])
    base.save(OUT, format="ICO", sizes=[(im.size[0], im.size[1]) for im in images])
    print(f"wrote {OUT} with sizes {sizes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
