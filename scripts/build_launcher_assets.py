"""Draw the launcher logo and the Windows icon.

Run this from the repository root:

    python scripts/build_launcher_assets.py

It writes ``assets/launcher_logo.png`` (the picture in the installer window)
and ``assets/launcher.ico`` (the icon of the Windows launcher exe). Both use
the colours of the app icon, so the launcher looks like part of the app.
"""

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
LOGO_PNG = ASSETS / "launcher_logo.png"
LOGO_ICO = ASSETS / "launcher.ico"

# Same palette as assets/icon_1024.png.
NAVY = (11, 27, 43, 255)
BLUE = (46, 163, 242, 255)
GREEN = (34, 197, 139, 255)
ORANGE = (251, 191, 36, 255)
WHITE = (255, 255, 255, 255)

SIZE = 1024
SUPERSAMPLE = 4


def _scaled(value):
    return int(round(value * SUPERSAMPLE))


def draw_logo(size=SIZE):
    """Return the launcher logo: the orbit emblem with a download arrow."""
    big = size * SUPERSAMPLE
    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))

    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, big - 1, big - 1], radius=_scaled(size * 0.205), fill=255
    )
    image.paste(Image.new("RGBA", (big, big), NAVY), (0, 0), mask)
    draw = ImageDraw.Draw(image)

    # Orbit ring.
    draw.ellipse(
        [_scaled(146), _scaled(300), _scaled(890), _scaled(740)],
        outline=BLUE,
        width=_scaled(34),
    )

    # Planet.
    draw.ellipse(
        [_scaled(250), _scaled(362), _scaled(550), _scaled(662)],
        fill=GREEN,
    )

    # Download arrow, centred on the planet.
    draw.rectangle(
        [_scaled(374), _scaled(438), _scaled(426), _scaled(508)], fill=WHITE
    )
    draw.polygon(
        [
            (_scaled(336), _scaled(500)),
            (_scaled(464), _scaled(500)),
            (_scaled(400), _scaled(578)),
        ],
        fill=WHITE,
    )

    # Satellite on the ring.
    draw.ellipse(
        [_scaled(806), _scaled(454), _scaled(914), _scaled(562)], fill=ORANGE
    )

    return image.resize((size, size), Image.LANCZOS)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if "--check" in argv:
        for path in (LOGO_PNG, LOGO_ICO):
            if not path.is_file():
                raise SystemExit("missing " + str(path))
        print("assets=ok")
        return 0

    ASSETS.mkdir(parents=True, exist_ok=True)
    master = draw_logo(SIZE)
    master.resize((512, 512), Image.LANCZOS).save(LOGO_PNG, optimize=True)
    master.save(
        LOGO_ICO,
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print("wrote " + str(LOGO_PNG.relative_to(ROOT)))
    print("wrote " + str(LOGO_ICO.relative_to(ROOT)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
