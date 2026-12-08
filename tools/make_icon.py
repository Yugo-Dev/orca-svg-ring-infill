"""Draw the plugin icon (packaging/icon.png) with the plugin's own ring geometry.

    python tools/make_icon.py

Needs Pillow in the dev environment; the plugin itself does not.
"""
import pathlib
import sys

from PIL import Image, ImageDraw

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "svg_ring_infill"))
import fake_orca  # noqa: E402

fake_orca.install()
import svg_ring_infill as P  # noqa: E402

SIZE = 512
SS = 4  # supersampling
BG = (18, 38, 41)
PART = (31, 61, 64)
RING = (77, 208, 196)
LINE = (255, 255, 255)


def main():
    polylines, doc_center = P.parse_svg(P.SAMPLE_SVG)
    geom = P.source_geometry(polylines)
    half = 20.0
    placed = P.place(geom, P.anchor_point(geom, doc_center, "bbox_center"), 1.05, -20.0, (0.0, 0.0))
    field = P.RingField(placed, 1.6, 4.0, True, (-half, -half, half, half), 400)
    part = P.Polygon([(-half, -half), (half, -half), (half, half), (-half, half)])

    s = SIZE * SS
    scale = s * 0.78 / (2 * half)
    to_px = lambda x, y: (s / 2 + x * scale, s / 2 - y * scale)  # noqa: E731
    img = Image.new("RGB", (s, s), BG)
    d = ImageDraw.Draw(img)
    r = int(s * 0.16)
    d.rounded_rectangle([to_px(-half, half), to_px(half, -half)], radius=r // 3, fill=PART)
    for piece in field.clip(part):
        d.polygon([to_px(x, y) for x, y in piece.exterior.coords], fill=RING)
        for hole in piece.interiors:
            d.polygon([to_px(x, y) for x, y in hole.coords], fill=PART)
    for line in getattr(placed, "geoms", [placed]):
        if hasattr(line, "coords") and len(line.coords) > 1:
            d.line([to_px(x, y) for x, y in line.coords], fill=LINE, width=int(0.55 * scale), joint="curve")
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, s - 1, s - 1], radius=r, fill=255)
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    out = out.resize((SIZE, SIZE), Image.LANCZOS)
    path = ROOT / "packaging" / "icon.png"
    out.save(path, optimize=True)
    print(path, path.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
