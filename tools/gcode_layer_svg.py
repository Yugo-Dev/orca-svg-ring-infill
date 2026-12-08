"""Draw one layer of an OrcaSlicer G-code file as an SVG, coloured by extrusion type.

    python tools/gcode_layer_svg.py print.gcode --z 3.0 -o layer.svg

Used to check what the plugin did to the infill without opening the Preview.
"""
import argparse
import re

COLORS = {
    "Internal solid infill": "#009688",
    "Sparse infill": "#e53935",
    "Inner wall": "#bbbbbb",
    "Outer wall": "#888888",
}


def parse_layer(path, z_target, tol=1e-3):
    segs = []
    x = y = z = 0.0
    kind = ""
    absolute_e = False
    last_e = 0.0
    for line in open(path, encoding="utf-8", errors="replace"):
        if line.startswith(";TYPE:"):
            kind = line[6:].strip()
            continue
        if line.startswith("M82"):
            absolute_e = True
        elif line.startswith("M83"):
            absolute_e = False
        if not (line.startswith("G1 ") or line.startswith("G0 ") or line.startswith("G2 ") or line.startswith("G3 ")):
            continue
        code = line.split(";", 1)[0]
        vals = dict((m.group(1), float(m.group(2))) for m in re.finditer(r"([XYZE])(-?[\d.]+)", code))
        nx, ny = vals.get("X", x), vals.get("Y", y)
        z = vals.get("Z", z)
        e = vals.get("E")
        extruding = False
        if e is not None:
            extruding = (e - last_e > 0) if absolute_e else e > 0
            if absolute_e:
                last_e = e
        if extruding and abs(z - z_target) < tol and (nx, ny) != (x, y):
            segs.append((kind, x, y, nx, ny))
        x, y = nx, ny
    return segs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("gcode")
    ap.add_argument("--z", type=float, required=True)
    ap.add_argument("-o", "--out", required=True)
    a = ap.parse_args()
    segs = parse_layer(a.gcode, a.z)
    if not segs:
        raise SystemExit(f"no extrusion at z={a.z}")
    xs = [v for s in segs for v in (s[1], s[3])]
    ys = [v for s in segs for v in (s[2], s[4])]
    x0, x1, y0, y1 = min(xs) - 2, max(xs) + 2, min(ys) - 2, max(ys) + 2
    by_kind = {}
    for k, ax, ay, bx, by in segs:
        by_kind.setdefault(k, []).append(f"M{ax:.3f} {-ay:.3f}L{bx:.3f} {-by:.3f}")
    body = "".join(
        f'<path d="{"".join(d)}" stroke="{COLORS.get(k, "#7e57c2")}" stroke-width="0.4" fill="none" '
        f'stroke-linecap="round"><title>{k}</title></path>'
        for k, d in by_kind.items())
    legend = " / ".join(f"{k}: {len(v)}" for k, v in by_kind.items())
    with open(a.out, "w", encoding="utf-8") as f:
        f.write(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0} {-y1} {x1 - x0} {y1 - y0}" '
                f'width="600" height="{600 * (y1 - y0) / (x1 - x0):.0f}" style="background:#fff">'
                f'<title>z={a.z} {legend}</title>{body}</svg>')
    print(legend)


if __name__ == "__main__":
    main()
