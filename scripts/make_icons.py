"""Generate the OrbitAutoPilot app icon (PNG + multi-size .icns).

Run with ``python scripts/make_icons.py``; the generated files are committed so
the build does not need an image toolchain.
"""

import struct
from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent.parent / "assets"
BASE_SIZE = 1024

# (icns type, pixel size) pairs covering 16pt..512pt at 1x and 2x.
ICNS_ENTRIES = (
    ("ic11", 32),
    ("ic12", 64),
    ("ic07", 128),
    ("ic13", 256),
    ("ic08", 256),
    ("ic14", 512),
    ("ic09", 512),
    ("ic10", 1024),
)


def draw_icon(size=BASE_SIZE):
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    margin = int(size * 0.055)
    radius = int(size * 0.22)
    draw.rounded_rectangle(
        (margin, margin, size - margin, size - margin),
        radius=radius,
        fill=(13, 24, 43, 255),
        outline=(56, 189, 248, 255),
        width=max(2, int(size * 0.012)),
    )

    ring_box = (int(size * 0.20), int(size * 0.31), int(size * 0.80), int(size * 0.69))
    draw.ellipse(ring_box, outline=(56, 189, 248, 255), width=max(3, int(size * 0.028)))

    core_radius = int(size * 0.105)
    centre = (size // 2, size // 2)
    draw.ellipse(
        (
            centre[0] - core_radius,
            centre[1] - core_radius,
            centre[0] + core_radius,
            centre[1] + core_radius,
        ),
        fill=(16, 185, 129, 255),
    )

    moon_radius = int(size * 0.045)
    moon = (int(size * 0.755), int(size * 0.5))
    draw.ellipse(
        (
            moon[0] - moon_radius,
            moon[1] - moon_radius,
            moon[0] + moon_radius,
            moon[1] + moon_radius,
        ),
        fill=(251, 191, 36, 255),
    )
    return image


def write_icns(source, destination, entries=ICNS_ENTRIES):
    chunks = []
    for icns_type, pixels in entries:
        resized = source.resize((pixels, pixels), Image.LANCZOS)
        png_path = destination.with_suffix(f".{icns_type}.png")
        resized.save(png_path, format="PNG")
        payload = png_path.read_bytes()
        png_path.unlink()
        chunks.append(icns_type.encode("ascii") + struct.pack(">I", len(payload) + 8) + payload)

    body = b"".join(chunks)
    with open(destination, "wb") as handle:
        handle.write(b"icns" + struct.pack(">I", len(body) + 8) + body)


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    icon = draw_icon()
    png_path = ASSETS / "icon_1024.png"
    icns_path = ASSETS / "OrbitAutoPilot.icns"
    icon.save(png_path, format="PNG")
    write_icns(icon, icns_path)
    print(f"wrote {png_path} ({png_path.stat().st_size} bytes)")
    print(f"wrote {icns_path} ({icns_path.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
