"""Build every Windows icon format from the official source artwork.

Source: ``assets/icon-source.png`` — the official dark graphite icon supplied
by the product owner (transparent background, soft shadow).  The composition,
proportions and colours are never changed; the script only removes the drop
shadow (Windows draws icons on many backgrounds), crops the artwork to a
square and renders the required raster sizes.

Outputs:

* ``assets/app.png``        — 1024×1024 master, used by the window and docs
* ``assets/app-256.png`` … ``app-16.png`` — the required PNG sizes
* ``assets/app.ico``        — multi-resolution Windows icon (EXE, taskbar, window)
* ``assets/tray.ico``       — 16–32 px build for the notification area
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
SOURCE = ASSETS / "icon-source.png"
PNG_SIZES = (1024, 256, 128, 64, 32, 16)
ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
TRAY_SIZES = (16, 20, 24, 32)


def load_square() -> Image.Image:
    """Rebuild the artwork as a clean Windows icon.

    The supplied artwork is drawn with a soft drop shadow whose alpha never
    exceeds ~170 and with the body starting at ~175.  Windows draws icons on
    many different backgrounds, so the shadow must go while the body's own
    anti-aliased edge stays:

    1. locate the body with the alpha channel;
    2. remap alpha with a narrow window (170 → 235), which removes the shadow
       and keeps a one-pixel-smooth silhouette at every raster size;
    3. crop to the silhouette and centre it on a square canvas.

    Composition, proportions, colours and every inner element stay untouched.
    """
    image = Image.open(SOURCE).convert("RGBA")
    alpha = image.getchannel("A")
    body_box = alpha.point(lambda value: 255 if value >= 240 else 0).getbbox()
    if body_box is None:  # pragma: no cover - defensive
        raise SystemExit("Не найден корпус иконки")
    low, high = 170, 235

    def _level(value: int) -> int:
        if value <= low:
            return 0
        if value >= high:
            return 255
        return int(round((value - low) * 255 / (high - low)))

    clean_alpha = alpha.point(_level)
    icon = image.copy()
    icon.putalpha(clean_alpha)
    silhouette = icon.crop(clean_alpha.getbbox())
    side = max(silhouette.width, silhouette.height)
    margin = int(round(side * 0.03))
    canvas = side + margin * 2
    square = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    square.paste(
        silhouette,
        ((canvas - silhouette.width) // 2, (canvas - silhouette.height) // 2),
    )
    return square.resize((1024, 1024), Image.LANCZOS)


def _boost_contrast(image: Image.Image) -> Image.Image:
    """Lift the glyphs a little for 16–24 px slots without changing colours."""
    red, green, blue, alpha = image.split()

    def _curve(value: int) -> int:
        shifted = (value - 18) * 1.15 + 18
        return max(0, min(255, int(round(shifted))))

    table = [_curve(value) for value in range(256)]
    return Image.merge(
        "RGBA",
        (
            red.point(table),
            green.point(table),
            blue.point(table),
            alpha,
        ),
    )


def render(master: Image.Image, size: int, *, sharpen: bool = True) -> Image.Image:
    small = master.resize((size, size), Image.LANCZOS)
    if sharpen and size <= 64:
        # Small raster sizes lose the thin lines; a light unsharp mask keeps the
        # letter and the badge readable without changing the design.
        small = small.filter(ImageFilter.UnsharpMask(radius=0.6, percent=60, threshold=2))
    if size <= 24:
        small = _boost_contrast(small)
    return small


def main() -> None:
    master = load_square()
    master_1024 = render(master, 1024, sharpen=False)
    master_1024.save(ASSETS / "app.png")
    for size in PNG_SIZES:
        render(master, size).save(ASSETS / f"app-{size}.png")
    ico_images = [render(master, size) for size in ICO_SIZES]
    ico_images[-1].save(
        ASSETS / "app.ico",
        format="ICO",
        sizes=[(size, size) for size in ICO_SIZES],
        append_images=ico_images[:-1],
    )
    tray_images = [render(master, size) for size in TRAY_SIZES]
    tray_images[-1].save(
        ASSETS / "tray.ico",
        format="ICO",
        sizes=[(size, size) for size in TRAY_SIZES],
        append_images=tray_images[:-1],
    )
    print("app.ico", (ASSETS / "app.ico").stat().st_size)
    print("tray.ico", (ASSETS / "tray.ico").stat().st_size)
    print("app.png", master_1024.size)


if __name__ == "__main__":
    main()
