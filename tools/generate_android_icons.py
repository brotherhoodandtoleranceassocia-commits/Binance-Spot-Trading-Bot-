#!/usr/bin/env python3
"""Generate standard Android launcher PNG density assets from assets/app-icon.svg.

Install: pip install cairosvg pillow
Run: python tools/generate_android_icons.py
"""
from pathlib import Path
import io

import cairosvg
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "assets" / "app-icon.svg"
OUTPUT = ROOT / "android-res"
DENSITIES = {
    "mdpi": 48,
    "hdpi": 72,
    "xhdpi": 96,
    "xxhdpi": 144,
    "xxxhdpi": 192,
}


def main():
    if not SOURCE.is_file():
        raise SystemExit(f"Missing source icon: {SOURCE}")
    for density, size in DENSITIES.items():
        png = cairosvg.svg2png(url=str(SOURCE), output_width=size, output_height=size)
        image = Image.open(io.BytesIO(png)).convert("RGBA")
        target = OUTPUT / f"mipmap-{density}"
        target.mkdir(parents=True, exist_ok=True)
        image.save(target / "ic_launcher.png", optimize=True)
        image.save(target / "ic_launcher_round.png", optimize=True)
        print(f"Created {target}/ic_launcher.png ({size}x{size})")


if __name__ == "__main__":
    main()
