"""Render Flit's mark (assets/brand/*.svg) into the icons the app and the README use.

    uv run --no-project --with playwright --with pillow scripts/build-icons.py
    uv run --no-project --with playwright --with pillow scripts/build-icons.py --preview sheet.png

Outputs:
    app/assets/app.ico   window, taskbar, Start menu shortcut and tray (16-256 px)
    app/assets/tray.png  64 px image pystray is created with
    assets/logo.svg      README logo (a copy of flit-mark.svg)

Sizes up to SMALL_MAX come from flit-mark-small.svg, which is drawn for small pixel grids
(no glows, heavier panels); larger ones from flit-mark.svg. The SVGs are rasterised by
Edge (the browser that ships with Windows), so what you see in a browser is what ships.
--preview writes a contact sheet (every size on dark and light, small ones magnified).
"""

from __future__ import annotations

import argparse
import base64
import io
import shutil
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
BRAND = ROOT / "assets" / "brand"
FULL_SVG = BRAND / "flit-mark.svg"
SMALL_SVG = BRAND / "flit-mark-small.svg"
ICO_SIZES = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
SMALL_MAX = 32


def render(sizes: list[int]) -> dict[int, Image.Image]:
    from playwright.sync_api import sync_playwright

    def data_url(path: Path) -> str:
        return "data:image/svg+xml;base64," + base64.b64encode(path.read_bytes()).decode()

    out: dict[int, Image.Image] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")
        page = browser.new_page(device_scale_factor=1)
        for size in sizes:
            src = data_url(SMALL_SVG if size <= SMALL_MAX else FULL_SVG)
            page.set_content(
                f'<html><body style="margin:0;background:transparent">'
                f'<img id="i" src="{src}" width="{size}" height="{size}" style="display:block"></body></html>'
            )
            page.wait_for_function("document.getElementById('i').complete")
            png = page.locator("#i").screenshot(omit_background=True)
            out[size] = Image.open(io.BytesIO(png)).convert("RGBA")
        browser.close()
    return out


def contact_sheet(images: dict[int, Image.Image], path: Path) -> None:
    pad, zoom = 16, 4
    small = [s for s in images if s <= 48]
    width = pad + sum(s + pad for s in images) + sum(s * zoom + pad for s in small)
    height = pad * 2 + max(max(images), max(s * zoom for s in small))
    sheet = Image.new("RGBA", (width, height * 2), (0, 0, 0, 0))
    draw = ImageDraw.Draw(sheet)
    for row, bg in enumerate([(32, 32, 32, 255), (243, 243, 243, 255)]):
        draw.rectangle((0, row * height, width, (row + 1) * height), fill=bg)
        x = pad
        for size, img in images.items():
            sheet.alpha_composite(img, (x, row * height + pad))
            x += size + pad
        for size in small:
            big = images[size].resize((size * zoom, size * zoom), Image.NEAREST)
            sheet.alpha_composite(big, (x, row * height + pad))
            x += size * zoom + pad
    sheet.save(path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preview", type=Path, help="only write a contact sheet to this PNG")
    args = parser.parse_args()

    images = render(sorted(set(ICO_SIZES)))
    if args.preview:
        contact_sheet(images, args.preview)
        print(f"wrote {args.preview}")
        return

    assets = ROOT / "app" / "assets"
    largest = images[max(ICO_SIZES)]
    # Every frame is supplied as drawn: no frame is a downscale of another.
    largest.save(
        assets / "app.ico",
        format="ICO",
        sizes=[(s, s) for s in ICO_SIZES],
        append_images=[images[s] for s in ICO_SIZES if s != max(ICO_SIZES)],
    )
    images[64].save(assets / "tray.png")
    shutil.copyfile(FULL_SVG, ROOT / "assets" / "logo.svg")
    print("wrote app/assets/app.ico, app/assets/tray.png, assets/logo.svg")


if __name__ == "__main__":
    main()
