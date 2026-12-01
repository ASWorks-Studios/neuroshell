#!/usr/bin/env python3
"""Generate crisp Swiss-minimalist NeuroShell geometric logo and multi-size icon suite."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]

# Centered exact geometry on a 512x512 architectural squircle:
#   Horizontal content bounds: x = 104 .. 408 (center = 256.0)
#   Vertical content bounds:   y = 160 .. 352 (center = 256.0)
CLEAN_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" width="512" height="512">
  <rect x="16" y="16" width="480" height="480" rx="108" ry="108" fill="#0B0D11" />
  <rect x="17.5" y="17.5" width="477" height="477" rx="106.5" ry="106.5" fill="none" stroke="#252A34" stroke-width="3" />

  <!-- Architectural N-spine pillar with 45-degree precision top chamfer -->
  <polygon points="104,160 120,160 136,176 136,352 104,352" fill="#6E7785" />

  <!-- Bold flat-white beveled terminal chevron '>' -->
  <polygon points="164,160 218,160 314,256 218,352 164,352 260,256" fill="#F3F5F8" />

  <!-- Solid emerald block cursor '_' -->
  <rect x="324" y="314" width="84" height="38" rx="3" fill="#22C55E" />
</svg>
"""


def render_master(scale: int = 4) -> Image.Image:
    s = 512 * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    m = 16 * scale
    r = 108 * scale

    # Outer architectural housing (#0B0D11)
    draw.rounded_rectangle([m, m, s - m, s - m], radius=r, fill=(11, 13, 17, 255))

    # Crisp slate hairline border (#252A34)
    draw.rounded_rectangle(
        [m + 1.5 * scale, m + 1.5 * scale, s - m - 1.5 * scale, s - m - 1.5 * scale],
        radius=r - 1.5 * scale,
        outline=(37, 42, 52, 255),
        width=max(1, int(3 * scale)),
    )

    # Architectural N-spine pillar (#6E7785) with crisp top-right bevel
    draw.polygon(
        [
            (104 * scale, 160 * scale),
            (120 * scale, 160 * scale),
            (136 * scale, 176 * scale),
            (136 * scale, 352 * scale),
            (104 * scale, 352 * scale),
        ],
        fill=(110, 119, 133, 255),
    )

    # Primary flat-white beveled terminal chevron '>' (#F3F5F8)
    draw.polygon(
        [
            (164 * scale, 160 * scale),
            (218 * scale, 160 * scale),
            (314 * scale, 256 * scale),
            (218 * scale, 352 * scale),
            (164 * scale, 352 * scale),
            (260 * scale, 256 * scale),
        ],
        fill=(243, 245, 248, 255),
    )

    # Solid emerald terminal cursor block '_' (#22C55E)
    draw.rounded_rectangle(
        [324 * scale, 314 * scale, 408 * scale, 352 * scale],
        radius=max(1, int(3 * scale)),
        fill=(34, 197, 94, 255),
    )

    return img


def main() -> None:
    master_hi = render_master(scale=4)

    assets_dir = ROOT / "assets"
    store_dir = ROOT / "store_icons"
    tauri_icons_dir = ROOT / "desktop" / "src-tauri" / "icons"
    assets_dir.mkdir(parents=True, exist_ok=True)
    store_dir.mkdir(parents=True, exist_ok=True)
    tauri_icons_dir.mkdir(parents=True, exist_ok=True)

    (assets_dir / "logo.svg").write_text(CLEAN_SVG, encoding="utf-8")

    logo_512 = master_hi.resize((512, 512), Image.Resampling.LANCZOS)
    logo_512.save(assets_dir / "logo.png", format="PNG")
    logo_512.save(tauri_icons_dir / "icon.png", format="PNG")

    for dim, fname in [(32, "32x32.png"), (128, "128x128.png"), (256, "128x128@2x.png")]:
        master_hi.resize((dim, dim), Image.Resampling.LANCZOS).save(
            tauri_icons_dir / fname, format="PNG"
        )

    for dim, fname in [(71, "icon_71x71.png"), (150, "icon_150x150.png"), (300, "icon_300x300.png")]:
        master_hi.resize((dim, dim), Image.Resampling.LANCZOS).save(
            store_dir / fname, format="PNG"
        )

    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    ico_frames = [master_hi.resize(sz, Image.Resampling.LANCZOS) for sz in ico_sizes]
    ico_frames[-1].save(assets_dir / "icon.ico", format="ICO", sizes=ico_sizes)
    ico_frames[-1].save(tauri_icons_dir / "icon.ico", format="ICO", sizes=ico_sizes)

    print("Regenerated clean geometric NeuroShell icons.")


if __name__ == "__main__":
    main()
