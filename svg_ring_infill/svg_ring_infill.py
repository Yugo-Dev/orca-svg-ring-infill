# /// script
# requires-python = ">=3.12"
# dependencies = ["numpy>=2.0", "shapely>=2.0", "svgelements>=1.9"]
#
# [tool.orcaslicer.plugin]
# name = "SVG Ring Infill"
# description = "Turns the lines of an SVG drawing into infill: rings orbit the drawn lines at a set spacing. Move and rotate the pattern center, give each object its own settings. English and Japanese."
# author = "Yugo Itami"
# version = "0.3.4"
# ///
# Copyright 2026 Yugo Itami
# SPDX-License-Identifier: Apache-2.0
"""SVG Ring Infill for OrcaSlicer.

WHAT IT DOES
  The lines drawn in an SVG (paths, lines, polylines, polygons, rects, circles,
  ellipses; fills are ignored, only the outlines count) are placed on every
  object. Around those lines, bands are generated at distance 0, s, 2s, 3s ...
  (s = ring spacing) -- the infill "orbits" the drawing like contour lines.
  On every layer the sparse infill area is replaced by those bands.

HOW (plugin API limits)
  LayerRegion.fills (the toolpaths) are read-only for plugins. What a plugin can
  edit is LayerRegion.fill_surfaces at Step.posPrepareInfill: after the infill
  regions are prepared and before the fills are generated. So the sparse
  (stInternal) surfaces are intersected with the ring bands, the pieces are
  retyped stInternalSolid, and everything between the bands is dropped (nothing
  prints there). OrcaSlicer then draws each narrow band itself; with
  "detect narrow internal solid infill" on it uses the concentric pattern, so
  each band becomes loops following the ring.

CENTER
  The SVG's anchor point (bbox center of the drawing by default) is placed at
  the object's footprint center plus (center_offset_x_mm, center_offset_y_mm).
  Moving the offset moves the center of the whole ring pattern.

CONFIG
  Plugins dialog > SVG Ring Infill > Config: a custom page with an SVG picker,
  a live preview and a draggable center. The same keys can be edited as JSON.
"""
import hashlib
import io
import json
import math
import os
import re
import sys
import time
import traceback

try:  # installed by OrcaSlicer from the PEP 723 header above
    import numpy as np
except ImportError:  # pragma: no cover - reported from execute()
    np = None

# Imported at module load on purpose: OrcaSlicer's audit hook gates file opens
# during slicing, and shapely / svgelements load shared libraries when imported.
try:
    import shapely
    from shapely import affinity
    from shapely.geometry import LineString, MultiLineString, Point, Polygon, box
    from shapely.ops import nearest_points
    from shapely.strtree import STRtree
    from shapely.validation import make_valid
except ImportError:  # pragma: no cover
    shapely = None

try:
    import svgelements as _svg
except ImportError:  # pragma: no cover
    _svg = None

import orca

LOG = "[svg_ring_infill]"
PX_TO_MM = 25.4 / 96.0  # CSS px at 96 ppi, the unit svgelements reifies to

SAMPLE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="40mm" viewBox="0 0 40 40">'
    '<path d="M4 20 C 11 4, 17 4, 20 20 S 29 36, 36 20" fill="none" stroke="black"/>'
    '<circle cx="20" cy="20" r="3" fill="none" stroke="black"/>'
    "</svg>"
)

DEFAULTS = {
    "enabled": True,
    "svg_data": SAMPLE_SVG,      # SVG text (set from the config page)
    "svg_path": "",              # optional: read this file instead of svg_data
    "scale": 1.0,                # multiplier on the SVG's physical size
    "rotation_deg": 0.0,         # counter-clockwise, seen from above
    "anchor": "bbox_center",     # "bbox_center" | "document_center" | "origin"
    "center_offset_x_mm": 0.0,   # pattern center relative to the object center
    "center_offset_y_mm": 0.0,
    "ring_spacing_mm": 0.0,      # distance between rings; 0 = from the sparse infill density
                                 # (band / density). At 100 % density the bands are packed.
    "band_width_mm": 0.0,        # 0 = auto: 2 x internal solid infill line width
    "include_source_lines": True,  # also print a band right on the drawn lines
    "max_rings": 400,            # safety cap per object
    "preview_size_mm": 60.0,     # config page only: size of the preview square
    "preview_density_pct": 15.0,  # config page only: density the preview assumes for spacing 0
    "objects": {},               # per-object settings: {"object name": {key: value, ...}}
    "language": "auto",          # "auto" (OrcaSlicer's language) | "en" | "ja"
}

ANCHORS = ("bbox_center", "document_center", "origin")

# Keys an object may set for itself in cfg["objects"][name]; the rest are shared.
OBJECT_KEYS = ("enabled", "svg_data", "svg_path", "scale", "rotation_deg", "anchor",
               "center_offset_x_mm", "center_offset_y_mm", "ring_spacing_mm", "band_width_mm",
               "include_source_lines", "max_rings")


def log(msg):
    print(f"{LOG} {msg}", file=sys.stderr, flush=True)


# =============================================================================
# Languages (English and Japanese)
# =============================================================================
# The language follows the plugin config ("language": "auto" | "en" | "ja"). "auto" uses
# OrcaSlicer's own UI language, which orca.host.app_info() gives on the UI thread only: it is
# asked when the config page opens and on application events (a slice starting, say), and
# kept for the slicing thread. Before any of those, the OS locale decides, else English.
# No OrcaSlicer file is read for this: its config file also holds sign-in tokens.

LANGUAGES = ("en", "ja")

MESSAGES = {
    "en": {
        "not_number": "{key} must be a number (got {value!r})",
        "not_finite": "{key} must be finite (got {value})",
        "too_small": "{key} must be at least {lo:g} (got {value:g})",
        "too_large": "{key} must be at most {hi:g} (got {value:g})",
        "no_svg_root": "the SVG has no <svg> root element",
        "path_denied": ("OrcaSlicer did not allow reading {path}. Allow it on the Permissions tab of "
                        "File > Plugins (files and folders, read), or load the SVG on the plugin's "
                        "Config page instead, then slice again."),
        "path_unreadable": "cannot read the SVG file {path}: {error}",
        "no_svg": "no SVG is set: open File > Plugins > SVG Ring Infill > Config and load one",
        "no_lines": "the SVG has no lines to use (path, line, polyline, polygon, rect, circle or ellipse)",
        "bad_anchor": "anchor must be one of {choices} (got {value!r})",
        "band_too_narrow": ("the band width {band:.2f} mm is narrower than one internal solid infill "
                            "line ({line:.2f} mm)"),
        "spacing_too_narrow": ("the ring spacing {spacing:.2f} mm is narrower than one band ({band:.2f} mm): "
                               "use at least {minimum:.2f} mm, or 0 for automatic"),
        "own": "own settings",
        "shared": "shared settings",
        "object": "object",
        "disabled": "{label}: disabled",
        "missing_deps": "SVG Ring Infill needs {names}; installing them failed (is the computer online?)",
        "failed": "SVG Ring Infill failed ({error}); see the Python log",
        "cancelled": "cancelled",
        "dense": "dense",
        "summary": ("{label}: {rings} rings (band {band:.2f} mm, spacing {spacing}) on {layers} layers, "
                    "{fill:.0f}% of the infill area filled"),
        "reused": ("OrcaSlicer reused the slices of an identical object, so this object got that object's "
                   "pattern. Change any per-object setting of one of them (the wall count, say) to slice "
                   "it on its own"),
        "nothing": "no layer had sparse infill to replace",
        "truncated": "stopped at max_rings={max_rings}, so the far corners may be empty",
    },
    "ja": {
        "not_number": "{key} は数値で指定してください（現在: {value!r}）",
        "not_finite": "{key} に有限の数値を指定してください（現在: {value}）",
        "too_small": "{key} は {lo:g} 以上にしてください（現在: {value:g}）",
        "too_large": "{key} は {hi:g} 以下にしてください（現在: {value:g}）",
        "no_svg_root": "SVG に <svg> 要素がありません",
        "path_denied": ("{path} の読み取りが OrcaSlicer に許可されませんでした。ファイル > プラグイン の"
                        "「権限」タブで読み取りを許可するか、プラグインの設定画面で SVG を読み込んでから、"
                        "もう一度スライスしてください。"),
        "path_unreadable": "SVG ファイル {path} を読めません: {error}",
        "no_svg": "SVG が設定されていません。ファイル > プラグイン > SVG Ring Infill の設定画面で読み込んでください",
        "no_lines": "SVG に使える線がありません（path・line・polyline・polygon・rect・circle・ellipse）",
        "bad_anchor": "anchor は {choices} のどれかにしてください（現在: {value!r}）",
        "band_too_narrow": "帯の幅 {band:.2f} mm が、内部ソリッドインフィルの線1本（{line:.2f} mm）より細いです",
        "spacing_too_narrow": ("周回の間隔 {spacing:.2f} mm が帯の幅（{band:.2f} mm）より狭いです。"
                               "{minimum:.2f} mm 以上にするか、0（自動）にしてください"),
        "own": "専用の設定",
        "shared": "共通の設定",
        "object": "オブジェクト",
        "disabled": "{label}: 無効",
        "missing_deps": "SVG Ring Infill には {names} が必要ですが、インストールに失敗しました（インターネットにつながっていますか？）",
        "failed": "SVG Ring Infill でエラーが起きました（{error}）。Python のログを確認してください",
        "cancelled": "キャンセルしました",
        "dense": "隙間なし",
        "summary": ("{label}: 周回 {rings} 本（帯 {band:.2f} mm、間隔 {spacing}）を {layers} 層に適用、"
                    "インフィル範囲の {fill:.0f}% を充填"),
        "reused": ("OrcaSlicer が同じ形・同じ設定のオブジェクトのスライス結果を使い回したため、"
                   "このオブジェクトは相手と同じ模様になりました。どちらかのオブジェクト別設定"
                   "（壁の数など）を1つ変えると、別々にスライスされます"),
        "nothing": "置き換えるスパースインフィルがある層はありませんでした",
        "truncated": "最大周回数 {max_rings} で止めたため、遠い角が空いている可能性があります",
    },
}

_lang = "en"           # language of the messages being produced right now
_detected_lang = None  # OrcaSlicer's UI language, once known


def normalize_lang(code):
    code = str(code or "").strip().lower().replace("-", "_")
    return "ja" if code.startswith("ja") else ("en" if code else None)


def _locale_language():
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        lang = normalize_lang(os.environ.get(var))
        if lang:
            return lang
    return None


def remember_ui_language():
    """Ask OrcaSlicer for its UI language and keep it. orca.host.app_info() answers only
    on the UI thread, so this is tried where OrcaSlicer calls the plugin from there: the
    config page and application events such as the start of a slice."""
    global _detected_lang
    try:
        info = orca.host.app_info()
    except Exception:  # noqa: BLE001 - not on the UI thread, or no such API
        return None
    lang = normalize_lang(info.get("language") if isinstance(info, dict) else getattr(info, "language", None))
    if lang:
        _detected_lang = lang
    return lang


def detect_language():
    """OrcaSlicer's UI language: asked now if this is the UI thread, else the answer kept
    from earlier in this session, else the OS locale, else English. No file is read."""
    return remember_ui_language() or _detected_lang or _locale_language() or "en"


def resolve_language(setting):
    lang = normalize_lang(setting) if str(setting or "auto").lower() != "auto" else None
    return lang if lang in LANGUAGES else detect_language()


def set_language(lang):
    global _lang
    _lang = lang if lang in LANGUAGES else "en"


def tr(msg_id, **kw):
    text = MESSAGES.get(_lang, MESSAGES["en"]).get(msg_id) or MESSAGES["en"][msg_id]
    return text.format(**kw)



# =============================================================================
# Config helpers
# =============================================================================

class ConfigError(ValueError):
    """A setting the user has to fix; shown as the slice error."""


def merge_config(raw):
    cfg = dict(DEFAULTS)
    try:
        stored = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        log(f"stored config is not valid JSON; using defaults")
        stored = {}
    if isinstance(stored, dict):
        for k, v in stored.items():
            if k in cfg:
                cfg[k] = v
    if not isinstance(cfg.get("objects"), dict):
        cfg["objects"] = {}
    return cfg


def config_for_object(cfg, name):
    """The shared settings with the object's own settings (by object name) on top.
    Returns (config, True when the object has settings of its own)."""
    own = cfg["objects"].get(name) if name else None
    if not isinstance(own, dict):
        return cfg, False
    out = dict(cfg)
    for k in OBJECT_KEYS:
        if k in own:
            out[k] = own[k]
    return out, True


def as_float(cfg, key, lo=None, hi=None):
    try:
        v = float(cfg[key])
    except (TypeError, ValueError):
        raise ConfigError(tr("not_number", key=key, value=cfg[key])) from None
    if not math.isfinite(v):
        raise ConfigError(tr("not_finite", key=key, value=v))
    if lo is not None and v < lo:
        raise ConfigError(tr("too_small", key=key, lo=lo, value=v))
    if hi is not None and v > hi:
        raise ConfigError(tr("too_large", key=key, hi=hi, value=v))
    return v


def truthy(v):
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def parse_number(value, default=None):
    """Serialized config value -> float. '0.45' -> 0.45; '105%' -> ('%', 105)."""
    if value is None:
        return default
    s = str(value).split(",")[0].strip()
    if not s:
        return default
    try:
        if s.endswith("%"):
            return ("%", float(s[:-1]))
        return float(s)
    except ValueError:
        return default


def resolve_line_width(raw_width, raw_fallback, nozzle):
    """OrcaSlicer line width semantics: mm, % of nozzle, or 0 = auto."""
    for raw in (raw_width, raw_fallback):
        v = parse_number(raw)
        if isinstance(v, tuple):
            return nozzle * v[1] / 100.0
        if v is not None and v > 0:
            return v
    return nozzle * 1.125  # Orca's automatic width for a 0 setting


# =============================================================================
# SVG -> polylines (mm, y up)
# =============================================================================

_SVG_TAG = re.compile(r"<svg\b[^>]*>", re.IGNORECASE | re.DOTALL)
_VIEWBOX = re.compile(r"""\bviewBox\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


def ensure_svg_size(text):
    """A root without width/height but with a viewBox: give it width/height equal to
    the viewBox size, so one user unit is one px. The config page does the same,
    which keeps its preview and the sliced result at the same size."""
    m = _SVG_TAG.search(text)
    if not m:
        raise ConfigError(tr("no_svg_root"))
    tag = m.group(0)
    has_w = re.search(r"\swidth\s*=", tag, re.IGNORECASE)
    has_h = re.search(r"\sheight\s*=", tag, re.IGNORECASE)
    vb = _VIEWBOX.search(tag)
    if (has_w and has_h) or not vb:
        return text
    nums = [float(x) for x in re.split(r"[\s,]+", vb.group(1).strip()) if x]
    if len(nums) != 4:
        return text
    extra = ""
    if not has_w:
        extra += f' width="{nums[2]:g}"'
    if not has_h:
        extra += f' height="{nums[3]:g}"'
    new_tag = tag[:4] + extra + tag[4:]
    return text[: m.start()] + new_tag + text[m.end():]


def parse_svg(text, step_mm=0.2):
    """SVG text -> (polylines, document_center).

    polylines: list of (pts (N,2) float64 in mm, y up, closed bool)
    document_center: (x, y) mm of the document's width/height center, y up
    Only geometry counts: every shape's outline is a line, fill is ignored.
    """
    if _svg is None:
        raise RuntimeError("svgelements is not installed (OrcaSlicer installs it from the plugin header)")
    text = ensure_svg_size(text)
    doc = _svg.SVG.parse(io.BytesIO(text.encode("utf-8")), reify=True, ppi=96.0)
    polylines = []
    for el in doc.elements():
        if not isinstance(el, _svg.Shape):
            continue
        vals = getattr(el, "values", {}) or {}
        if str(vals.get("display", "")).strip() == "none":
            continue
        if str(vals.get("visibility", "")).strip() in ("hidden", "collapse"):
            continue
        try:
            path = abs(_svg.Path(el))
        except Exception:  # noqa: BLE001 - a broken element should not kill the rest
            continue
        polylines.extend(_path_to_polylines(path, step_mm))
    w = _num(getattr(doc, "width", None))
    h = _num(getattr(doc, "height", None))
    center = ((w or 0.0) * PX_TO_MM / 2.0, -(h or 0.0) * PX_TO_MM / 2.0)
    return polylines, center


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _path_to_polylines(path, step_mm):
    out = []
    cur = []
    closed = False

    def flush():
        nonlocal cur, closed
        if cur:
            arr = np.asarray(cur, dtype=np.float64) * PX_TO_MM
            arr[:, 1] *= -1.0  # SVG y points down; the bed's y points up
            out.append((arr, closed))
        cur, closed = [], False

    for seg in path:
        if isinstance(seg, _svg.Move):
            flush()
            if seg.end is not None:
                cur = [(seg.end.x, seg.end.y)]
            continue
        if seg.start is None or seg.end is None:
            continue
        if not cur:
            cur = [(seg.start.x, seg.start.y)]
        if isinstance(seg, _svg.Close):
            if (seg.end.x, seg.end.y) != cur[-1]:
                cur.append((seg.end.x, seg.end.y))
            closed = True
            flush()
            continue
        if isinstance(seg, _svg.Line):
            cur.append((seg.end.x, seg.end.y))
            continue
        try:
            length_mm = float(seg.length(error=1e-4)) * PX_TO_MM
        except Exception:  # noqa: BLE001
            length_mm = math.dist((seg.start.x, seg.start.y), (seg.end.x, seg.end.y)) * PX_TO_MM
        n = max(2, int(math.ceil(length_mm / step_mm)))
        ts = np.linspace(0.0, 1.0, n + 1)[1:]
        for p in seg.npoint(ts):
            cur.append((float(p[0]), float(p[1])))
    flush()
    return out


# =============================================================================
# Placement and ring bands (pure shapely, mm)
# =============================================================================

def source_geometry(polylines):
    """Polylines -> one shapely geometry of the drawn lines (dots become points)."""
    lines, points = [], []
    for pts, closed in polylines:
        if len(pts) == 0:
            continue
        uniq = pts[np.r_[True, np.any(np.abs(np.diff(pts, axis=0)) > 1e-9, axis=1)]]
        if len(uniq) == 1:
            points.append(Point(uniq[0]))
            continue
        if closed and len(uniq) >= 3 and not np.allclose(uniq[0], uniq[-1]):
            uniq = np.vstack([uniq, uniq[:1]])
        lines.append(LineString(uniq))
    parts = []
    if lines:
        parts.append(MultiLineString(lines))
    parts.extend(points)
    if not parts:
        return None
    return shapely.union_all(parts) if len(parts) > 1 else parts[0]


def anchor_point(geom, document_center, anchor):
    if anchor == "origin":
        return (0.0, 0.0)
    if anchor == "document_center":
        return document_center
    x0, y0, x1, y1 = geom.bounds
    return ((x0 + x1) / 2.0, (y0 + y1) / 2.0)


def place(geom, anchor_xy, scale, rotation_deg, center_xy):
    """Anchor to the origin, scale, rotate CCW, then move to center_xy."""
    g = affinity.translate(geom, -anchor_xy[0], -anchor_xy[1])
    if scale != 1.0:
        g = affinity.scale(g, scale, scale, origin=(0.0, 0.0))
    if rotation_deg:
        g = affinity.rotate(g, rotation_deg, origin=(0.0, 0.0))
    return affinity.translate(g, center_xy[0], center_xy[1])


def ring_radii(spacing, band_w, include_source, max_dist, max_rings):
    """[(inner, outer)] radius pairs of each band, nearest first."""
    out = []
    if include_source:
        out.append((0.0, band_w / 2.0))
    k = 1
    while len(out) < max_rings:
        d = k * spacing
        if d - band_w / 2.0 > max_dist:
            break
        out.append((d - band_w / 2.0, d + band_w / 2.0))
        k += 1
    return out


def coverage_distance(geom, extent):
    """Upper bound on the distance from any point of `extent` (x0,y0,x1,y1) to geom."""
    x0, y0, x1, y1 = extent
    c = Point((x0 + x1) / 2.0, (y0 + y1) / 2.0)
    _, g0 = nearest_points(c, geom)
    return max(math.dist((g0.x, g0.y), q) for q in ((x0, y0), (x0, y1), (x1, y0), (x1, y1)))


class RingField:
    """All ring bands of one object, ready to clip layer regions against."""

    def __init__(self, geom, band_w, spacing, include_source, extent, max_rings):
        self.band_w = band_w
        max_dist = coverage_distance(geom, extent) if geom is not None else 0.0
        radii = ring_radii(spacing, band_w, include_source, max_dist, max_rings)
        self.truncated = len(radii) >= max_rings
        clip = box(*extent).buffer(band_w)
        polys = []
        buffers = {}

        def buf(r):
            if r not in buffers:
                buffers[r] = geom.buffer(r, quad_segs=12, cap_style="round", join_style="round")
            return buffers[r]

        for inner, outer in radii:
            band = buf(outer) if inner <= 0 else buf(outer).difference(buf(inner))
            band = band.intersection(clip)
            polys.extend(_polygons(band))
            buffers.pop(inner, None)  # radii only grow; the inner ring is not needed again
        self.ring_count = len(radii)
        self.polys = [p.simplify(0.002) for p in polys if not p.is_empty]
        self.polys = [p for p in self.polys if not p.is_empty]
        self.tree = STRtree(self.polys) if self.polys else None
        self.min_area = 0.5 * band_w * band_w

    def clip(self, region):
        """region (shapely Polygon, mm) -> list of band pieces inside it."""
        if self.tree is None or region.is_empty:
            return []
        out = []
        for i in self.tree.query(region):
            piece = self.polys[int(i)].intersection(region)
            out.extend(p for p in _polygons(piece) if p.area >= self.min_area)
        return out


def _polygons(g):
    if g is None or g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    if hasattr(g, "geoms"):
        out = []
        for sub in g.geoms:
            out.extend(_polygons(sub))
        return out
    return []


def coverage_ratio(regions, pieces):
    a = sum(r.area for r in regions)
    return (sum(p.area for p in pieces) / a) if a > 0 else 0.0


# =============================================================================
# SVG loading (cached per text)
# =============================================================================

_parse_cache = {}


def load_svg_text(cfg):
    path = str(cfg.get("svg_path") or "").strip()
    if path:
        path = os.path.expanduser(path)
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read(), path
        except PermissionError:
            raise ConfigError(tr("path_denied", path=path)) from None
        except OSError as e:
            raise ConfigError(tr("path_unreadable", path=path, error=e)) from None
    text = str(cfg.get("svg_data") or "")
    if not text.strip():
        raise ConfigError(tr("no_svg"))
    return text, "svg_data"


def parsed_svg(text):
    key = hashlib.sha1(text.encode("utf-8")).hexdigest()
    hit = _parse_cache.get(key)
    if hit is None:
        polylines, doc_center = parse_svg(text)
        geom = source_geometry(polylines)
        if geom is None:
            raise ConfigError(tr("no_lines"))
        hit = (geom, doc_center, len(polylines))
        _parse_cache.clear()
        _parse_cache[key] = hit
    return hit


# =============================================================================
# OrcaSlicer glue
# =============================================================================

def expoly_to_shapely(e, unit):
    c = np.asarray(e.contour.as_array(), dtype=np.float64) * unit
    if len(c) < 3:
        return []
    holes = []
    for h in e.holes:
        a = np.asarray(h.as_array(), dtype=np.float64) * unit
        if len(a) >= 3:
            holes.append(a)
    poly = Polygon(c, holes)
    if not poly.is_valid:
        return _polygons(make_valid(poly))
    return [poly]


def shapely_to_expoly(poly, unit):
    ext = np.asarray(poly.exterior.coords, dtype=np.float64)[:-1]
    if len(ext) < 3:
        return None
    contour = np.round(ext / unit).astype(np.int64)
    holes = []
    for ring in poly.interiors:
        h = np.asarray(ring.coords, dtype=np.float64)[:-1]
        if len(h) >= 3:
            holes.append(np.round(h / unit).astype(np.int64))
    return orca.host.ExPolygon(contour, holes)


_SURFACE_ATTRS = ("thickness", "bridge_angle", "extra_perimeters")


def copy_surface(src, surface_type=None, expolygon=None):
    st = src.surface_type if surface_type is None else surface_type
    s = orca.host.Surface(st, src.expolygon if expolygon is None else expolygon)
    for attr in _SURFACE_ATTRS:
        try:
            setattr(s, attr, getattr(src, attr))
        except Exception:  # noqa: BLE001 - optional fill hints
            pass
    return s


RING_MARK = -2.0  # bridge_angle of the surfaces this plugin makes; negative = "no angle" to OrcaSlicer


def mark_ring_surface(s):
    try:
        s.bridge_angle = RING_MARK
    except Exception:  # noqa: BLE001
        pass
    return s


def is_ring_surface(s):
    return _safe(lambda: abs(float(s.bridge_angle) - RING_MARK) < 1e-9, False)


def scene_objects():
    """Name and footprint (mm) of each object in the project, for the config page."""
    out = []
    try:
        for o in orca.host.model().objects():
            try:
                bb = o.instance(0).bounding_box() if o.instance_count() else o.bounding_box()
                w, h = float(bb.size[0]), float(bb.size[1])
            except Exception:  # noqa: BLE001
                w = h = 0.0
            out.append({"name": str(o.name), "w": round(w, 2), "h": round(h, 2)})
    except Exception as e:  # noqa: BLE001 - the page still works with names typed in
        log(f"could not list the project's objects: {type(e).__name__}: {e}")
    return out


def first_region_value(print_object, key):
    try:
        for layer in print_object.layers():
            for lr in layer.regions():
                v = lr.region().config_value(key)
                if v is not None:
                    return v
    except Exception:  # noqa: BLE001
        pass
    return None


MIN_GAP_MM = 0.05  # keeps neighbouring bands apart, so OrcaSlicer does not merge them into one area


def region_density(lr, ctx):
    """Sparse infill density of a layer region as a fraction (0.15 for '15%')."""
    raw = _safe(lambda: lr.region().config_value("sparse_infill_density"))
    if raw is None:
        raw = _safe(lambda: ctx.config_value("sparse_infill_density"))
    v = parse_number(raw)
    if isinstance(v, tuple):
        return max(0.0, v[1] / 100.0)
    if isinstance(v, float):
        return max(0.0, v / 100.0 if v > 1.0 else v)
    return 0.15


def ring_spacing(spacing_cfg, band_w, density):
    """Distance between rings. 100 % density packs the bands; 0 in the config follows the
    density (band / density); otherwise the configured distance. None = nothing to fill."""
    if density >= 0.999:
        return band_w + MIN_GAP_MM
    if spacing_cfg > 0:
        return spacing_cfg
    if density <= 0:
        return None
    return max(band_w / density, band_w + MIN_GAP_MM)


def nozzle_mm(ctx):
    v = parse_number(_safe(lambda: ctx.config_value("nozzle_diameter")))
    return v if isinstance(v, float) and v > 0 else 0.4


def _safe(fn, default=None):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return default


class SvgRingInfill(orca.slicing.SlicingPipelineCapabilityBase):
    def get_name(self):
        return "SVG Ring Infill"

    def get_default_config(self):
        return dict(DEFAULTS)

    def has_config_ui(self):
        return True

    def on_lifecycle_event(self, event, ctx):
        # Runs on the thread that raised the event, often the UI thread: a chance to learn
        # OrcaSlicer's language before the slicing thread needs it.
        if _detected_lang is None or str(getattr(event, "name", "")) in ("SliceStarted", "NewProject", "ProjectOpened"):
            remember_ui_language()

    def get_config_ui(self):
        # Built each time the page opens, so the object list matches the project.
        def js(value):
            return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")
        return (CONFIG_UI_HTML.replace("__OBJECTS__", js(scene_objects()))
                .replace("__UI_LANG__", js(detect_language())))

    def _config(self):
        raw = None
        try:
            raw = self.get_config()
        except Exception as e:  # noqa: BLE001
            log(f"get_config failed ({type(e).__name__}: {e}); using defaults")
        return merge_config(raw)

    def execute(self, ctx):
        try:
            set_language(resolve_language(self._config().get("language")))
            return self._run(ctx)
        except ConfigError as e:
            log(f"config error: {e}")
            return orca.ExecutionResult.failure(orca.PluginResult.FatalError, f"SVG Ring Infill: {e}")
        except Exception as e:  # noqa: BLE001 - never let a raise escape into the slicer
            log("EXCEPTION:\n" + traceback.format_exc())
            return orca.ExecutionResult.failure(
                orca.PluginResult.RecoverableError, tr("failed", error=f"{type(e).__name__}: {e}"))

    def _run(self, ctx):
        if ctx.step != orca.slicing.Step.posPrepareInfill or ctx.object is None:
            return orca.ExecutionResult.success()
        po = ctx.object
        name = str(_safe(lambda: po.model_object().name, "") or "")
        cfg, own = config_for_object(self._config(), name)
        label = f"{name} ({tr('own') if own else tr('shared')})" if name else tr("object")
        if not truthy(cfg["enabled"]):
            return orca.ExecutionResult.success("SVG Ring Infill: " + tr("disabled", label=label))
        if np is None or shapely is None or _svg is None:
            missing = [n for n, m in (("numpy", np), ("shapely", shapely), ("svgelements", _svg)) if m is None]
            return orca.ExecutionResult.failure(
                orca.PluginResult.FatalError, tr("missing_deps", names=", ".join(missing)))
        t0 = time.time()
        unit = orca.slicing.unscale(1)

        scale = as_float(cfg, "scale", lo=1e-4)
        rotation = as_float(cfg, "rotation_deg")
        off_x = as_float(cfg, "center_offset_x_mm")
        off_y = as_float(cfg, "center_offset_y_mm")
        spacing_cfg = as_float(cfg, "ring_spacing_mm", lo=0.0)
        band_w = as_float(cfg, "band_width_mm", lo=0.0)
        max_rings = int(as_float(cfg, "max_rings", lo=1, hi=5000))
        anchor = str(cfg["anchor"])
        if anchor not in ANCHORS:
            raise ConfigError(tr("bad_anchor", choices=", ".join(ANCHORS), value=anchor))

        line_w = resolve_line_width(first_region_value(po, "internal_solid_infill_line_width"),
                                    _safe(lambda: ctx.config_value("line_width")), nozzle_mm(ctx))
        if band_w <= 0:
            band_w = 2.0 * line_w
        if band_w < line_w:
            raise ConfigError(tr("band_too_narrow", band=band_w, line=line_w))
        if 0 < spacing_cfg < band_w + MIN_GAP_MM:
            raise ConfigError(tr("spacing_too_narrow", spacing=spacing_cfg, band=band_w,
                                 minimum=band_w + MIN_GAP_MM))

        text, source = load_svg_text(cfg)
        geom, doc_center, n_lines = parsed_svg(text)

        bb = po.bounding_box()  # scaled, same frame as the sliced polygons
        extent = (bb[0] * unit, bb[1] * unit, bb[2] * unit, bb[3] * unit)
        center = ((extent[0] + extent[2]) / 2.0 + off_x, (extent[1] + extent[3]) / 2.0 + off_y)
        placed = place(geom, anchor_point(geom, doc_center, anchor), scale, rotation, center)
        include_source = truthy(cfg["include_source_lines"])
        fields = {}

        def field_for(spacing):
            key = round(spacing, 4)
            if key not in fields:
                fields[key] = RingField(placed, band_w, spacing, include_source, extent, max_rings)
            return fields[key]

        sparse_t = orca.host.SurfaceType.stInternal
        solid_t = orca.host.SurfaceType.stInternalSolid
        layers_changed = 0
        area_in = area_out = 0.0
        modes = set()
        already = 0  # surfaces this plugin made while slicing another object (shared layers)
        for layer in po.layers():
            if _safe(lambda: ctx.cancelled(), False):
                return orca.ExecutionResult.success("SVG Ring Infill: " + tr("cancelled"))
            changed = False
            for lr in layer.regions():
                surfaces = list(lr.fill_surfaces.surfaces)
                density = region_density(lr, ctx)
                dense = density >= 0.999
                # At 100 % OrcaSlicer has already turned the whole sparse area into internal
                # solid infill before this hook runs, so that is what gets the rings then.
                targets = (sparse_t, solid_t) if dense else (sparse_t,)
                marked = [s for s in surfaces if is_ring_surface(s)]
                if marked:
                    # OrcaSlicer let this object reuse the layers of an identical object,
                    # which this plugin has already ringed: leave them as they are.
                    already += len(marked)
                    continue
                if not any(s.surface_type in targets for s in surfaces):
                    continue
                spacing = ring_spacing(spacing_cfg, band_w, density)
                if spacing is None:
                    continue
                field = field_for(spacing)
                modes.add(tr("dense") if dense else f"{spacing:.2f} mm")
                rebuilt = []
                for s in surfaces:
                    if s.surface_type not in targets:
                        rebuilt.append(copy_surface(s))
                        continue
                    regions = expoly_to_shapely(s.expolygon, unit)
                    pieces = []
                    for r in regions:
                        pieces.extend(field.clip(r))
                    area_in += sum(r.area for r in regions)
                    area_out += sum(p.area for p in pieces)
                    for p in pieces:
                        e = shapely_to_expoly(p, unit)
                        if e is not None:
                            rebuilt.append(mark_ring_surface(copy_surface(s, solid_t, e)))
                lr.fill_surfaces.set(rebuilt)
                changed = True
            if changed:
                layers_changed += 1

        fill = (100.0 * area_out / area_in) if area_in > 0 else 0.0
        rings = max((f.ring_count for f in fields.values()), default=0)
        spacing_txt = ", ".join(sorted(modes)) or "-"
        msg = tr("summary", label=label, rings=rings, band=band_w, spacing=spacing_txt,
                 layers=layers_changed, fill=fill)
        if already and layers_changed == 0:
            msg += "; " + tr("reused")
        elif layers_changed == 0:
            msg += "; " + tr("nothing")
        if any(f.truncated for f in fields.values()):
            msg += "; " + tr("truncated", max_rings=max_rings)
        log(f"object {_safe(lambda: po.id())} {msg}; svg={source} lines={n_lines} "
            f"center=({center[0]:.2f},{center[1]:.2f}) {time.time() - t0:.2f}s")
        return orca.ExecutionResult.success(f"SVG Ring Infill: {msg}")


@orca.plugin
class SvgRingInfillPlugin(orca.base):
    def register_capabilities(self):
        orca.register_capability(SvgRingInfill)


# =============================================================================
# Config page (sandboxed iframe; talks to the host through window.orca)
# =============================================================================

CONFIG_UI_HTML = r"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8">
<style>
:root{--bg:var(--orca-bg,#fff);--fg:var(--orca-fg,#222);--muted:var(--orca-muted,#777);
--border:var(--orca-border,#ccc);--accent:var(--orca-accent,#009688);--accent-fg:var(--orca-accent-fg,#fff);}
*{box-sizing:border-box}
html,body{height:100%;margin:0;overflow:hidden}
body{background:var(--bg);color:var(--fg);font:13px/1.4 var(--orca-font,-apple-system,"Hiragino Sans",sans-serif)}
/* OrcaSlicer decides the size of the window this page lives in (often small), so the page
   fits itself into it: settings always in their own scrolling column, preview in what is left. */
.wrap{display:flex;gap:12px;height:100vh;padding:10px}
.left{flex:1 1 auto;min-width:0;min-height:0;display:flex;flex-direction:column;gap:4px}
.right{flex:0 0 320px;min-height:0;overflow-y:auto;padding-right:4px}
.pvbar{display:flex;align-items:center;justify-content:space-between;gap:6px}
.pvbar .hint{flex:1;min-width:0}
#togglePreview{padding:2px 8px;font-size:12px;white-space:nowrap}
#preview{flex:1 1 auto;min-height:0;width:100%;height:100%;border:1px solid var(--border);border-radius:6px;touch-action:none;cursor:grab;display:block;background:var(--bg)}
.left.collapsed #preview,.left.collapsed .pvnote{display:none}
.left.collapsed{flex:0 0 auto;height:auto!important}
@media (max-width:640px){
 .wrap{flex-direction:column;gap:8px}
 .left{flex:0 0 auto;height:42vh}
 .pvnote{display:none}
 .right{flex:1 1 auto;width:100%;padding-right:0}
 input[type=number],select{width:96px}
}
@media (max-width:640px) and (max-height:420px){.left{height:32vh}}
#preview.drag{cursor:grabbing}
fieldset{border:1px solid var(--border);border-radius:6px;margin:0 0 10px;padding:8px 10px}
legend{color:var(--muted);padding:0 4px}
label.row{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:4px 0}
label.row span{flex:1}
input[type=number],select{width:110px;padding:3px 5px;background:var(--bg);color:var(--fg);border:1px solid var(--border);border-radius:4px}
textarea{width:100%;height:90px;font:11px monospace;background:var(--bg);color:var(--fg);border:1px solid var(--border);border-radius:4px}
button{padding:4px 10px;border:1px solid var(--border);border-radius:4px;background:var(--bg);color:var(--fg);cursor:pointer}
button.primary{background:var(--accent);color:var(--accent-fg);border-color:var(--accent)}
.drop{border:1px dashed var(--border);border-radius:6px;padding:10px;text-align:center;color:var(--muted);margin-bottom:6px}
.drop.over{border-color:var(--accent);color:var(--accent)}
.filebtn{position:relative;display:inline-block;margin-bottom:6px;padding:5px 14px;border:1px solid var(--accent);border-radius:4px;background:var(--accent);color:var(--accent-fg);cursor:pointer}
.filebtn input{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:pointer}
.filebtn:has(input:disabled){opacity:.45;cursor:default}
.hint{color:var(--muted);font-size:12px}
#status{min-height:1.4em;font-size:12px}
.err{color:#d33}
.bar{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
#hidden{position:absolute;left:-10000px;top:0;width:10px;height:10px;overflow:hidden}
</style></head><body>
<div class="wrap">
 <div class="left" id="left">
  <div class="pvbar"><span id="status" class="hint"></span><button id="togglePreview" type="button"></button></div>
  <svg id="preview" xmlns="http://www.w3.org/2000/svg" role="img"></svg>
  <div class="hint pvnote"><span data-t="drag_hint"></span><span id="previewnote"></span></div>
 </div>
 <div class="right">
  <fieldset><legend data-t="target_legend"></legend>
   <select id="target" style="width:100%"></select>
   <div class="bar"><button id="makeOwn" data-t="make_own" hidden></button><button id="dropOwn" data-t="drop_own" hidden></button></div>
   <div class="hint" id="targetinfo"></div>
   <details><summary class="hint" data-t="add_by_name"></summary>
    <div class="bar"><input type="text" id="newName" data-tp="object_name" style="flex:1;padding:3px 5px;background:var(--bg);color:var(--fg);border:1px solid var(--border);border-radius:4px"><button id="addName" data-t="add"></button></div>
   </details>
  </fieldset>
  <fieldset><legend>SVG</legend>
   <div class="drop" id="drop"><label class="filebtn"><input type="file" id="file" accept=".svg,image/svg+xml"><span data-t="choose_file"></span></label><br>
    <span class="hint" data-t="file_hint"></span></div>
   <details><summary class="hint" data-t="paste_summary"></summary>
    <textarea id="svgtext" spellcheck="false"></textarea>
    <div class="bar"><button id="applyText" data-t="paste_apply"></button></div>
   </details>
   <details><summary class="hint" data-t="path_summary"></summary>
    <input type="text" id="svg_path" placeholder="/Users/.../pattern.svg  C:\...\pattern.svg" style="width:100%;padding:3px 5px;background:var(--bg);color:var(--fg);border:1px solid var(--border);border-radius:4px">
    <div class="hint" data-t="path_hint"></div>
   </details>
   <div class="hint" id="svginfo"></div>
  </fieldset>
  <fieldset><legend data-t="placement"></legend>
   <label class="row"><span data-t="offset_x"></span><input type="number" step="0.5" id="center_offset_x_mm"></label>
   <label class="row"><span data-t="offset_y"></span><input type="number" step="0.5" id="center_offset_y_mm"></label>
   <label class="row"><span data-t="scale"></span><input type="number" step="0.05" min="0.0001" id="scale"></label>
   <label class="row"><span data-t="rotation"></span><input type="number" step="5" id="rotation_deg"></label>
   <label class="row"><span data-t="anchor"></span><select id="anchor">
     <option value="bbox_center" data-t="anchor_bbox"></option>
     <option value="document_center" data-t="anchor_doc"></option>
     <option value="origin" data-t="anchor_origin"></option></select></label>
   <div class="bar"><button id="resetCenter" data-t="reset_center"></button></div>
  </fieldset>
  <fieldset><legend data-t="rings"></legend>
   <label class="row"><span data-t="spacing"></span><input type="number" step="0.5" min="0" id="ring_spacing_mm"></label>
   <label class="row"><span data-t="preview_density"></span><input type="number" step="5" min="1" max="100" id="preview_density_pct"></label>
   <div class="hint" data-t="spacing_hint"></div>
   <label class="row"><span data-t="band_width"></span><input type="number" step="0.05" min="0" id="band_width_mm"></label>
   <label class="row"><span data-t="include_lines"></span><input type="checkbox" id="include_source_lines"></label>
   <label class="row"><span data-t="max_rings"></span><input type="number" step="10" min="1" id="max_rings"></label>
   <label class="row"><span data-t="preview_size"></span><input type="number" step="10" min="5" id="preview_size_mm"></label>
   <label class="row"><span data-t="enabled"></span><input type="checkbox" id="enabled"></label>
  </fieldset>
  <fieldset><legend data-t="language"></legend>
   <select id="language" style="width:100%">
     <option value="auto" data-t="lang_auto"></option>
     <option value="en">English</option>
     <option value="ja">日本語</option></select>
  </fieldset>
  <div class="bar"><button class="primary" id="save" data-t="save"></button><button id="restore" data-t="restore"></button></div>
 </div>
</div>
<div id="hidden"></div>
<script>
(function(){
var I18N={
en:{choose_file:"Choose SVG file\u2026",hide_preview:"Hide preview",show_preview:"Show preview",drag_hint:"Drag on the preview to move the infill center (hold Shift for 1 mm steps). The cross marks the center. ",
 target_legend:"Applies to",make_own:"Create settings for this object",drop_own:"Delete object settings (use shared)",
 add_by_name:"Add by name (object not in the current scene)",object_name:"Object name",add:"Add",
 file_hint:"(OrcaSlicer's settings page does not accept dropped files.)",
 paste_summary:"Paste SVG text",paste_apply:"Use the pasted text",
 path_summary:"Use a file path (read at every slice)",
 path_hint:"Takes priority over the loaded SVG. OrcaSlicer asks for read permission at the first slice. Not shown in the preview.",
 placement:"Placement",offset_x:"Center offset X (mm)",offset_y:"Center offset Y (mm)",scale:"Scale",
 rotation:"Rotation (deg, counter-clockwise)",anchor:"SVG reference point",anchor_bbox:"Center of the drawing",
 anchor_doc:"Center of the page",anchor_origin:"Origin (0,0)",reset_center:"Move the center back to the object center",
 rings:"Rings",spacing:"Ring spacing (mm, 0 = from infill density)",preview_density:"Infill density for the preview (%)",
 spacing_hint:"With spacing 0 the spacing is band width ÷ infill density. At 100% density the bands are packed with no gaps, whatever the spacing.",
 band_width:"Band width (mm, 0 = auto)",include_lines:"Also put a band on the lines themselves",max_rings:"Maximum rings",
 preview_size:"Preview size (mm)",enabled:"Enabled",language:"Language",lang_auto:"Auto (OrcaSlicer's language)",
 save:"Save",restore:"Restore defaults",
 not_svg:"Not readable as SVG",lines_n:"{n} lines",no_svg:"No SVG",size_after:"placed size {w} × {h} mm",
 spacing_now:"ring spacing {s} mm",band_auto:"band width auto (preview uses {b} mm)",path_wins:"file path takes priority: {p}",
 disabled:"disabled",note_real:"The gray box is the outline of “{t}” ({w} × {h} mm).",
 note_virtual:"The gray box stands for the object (a preview size, not the real one).",
 all_objects:"All objects (shared settings)",has_own:"  ★ own settings",not_in_scene:"  (not in the scene)",
 info_shared:"These settings apply to every object without settings of its own.",
 info_own:"Editing the settings of “{t}”. Every object with this name uses them.",
 info_uses_shared:"“{t}” uses the shared settings (shown here). Press “Create settings for this object” to change them.",
 svg_error:"Cannot read the SVG: {e}",svg_loaded:"SVG loaded ({n} lines)",no_save:"(Not inside OrcaSlicer, so nothing is saved)",
 saved:"Saved",own_made:"Created settings for “{t}” (copied from the shared settings)",own_dropped:"“{t}” uses the shared settings again",
 file_error:"Cannot read the file",make_own_first:"Press “Create settings for this object” first",
 drop_none:"Nothing was dropped",drop_unreadable:"Could not read a file from the dropped data (types: {types}). Use the file button or paste the SVG text.",
 none:"none",read_only:"Read only"},
ja:{choose_file:"SVG ファイルを選択\u2026",hide_preview:"プレビューを隠す",show_preview:"プレビューを表示",drag_hint:"プレビュー上をドラッグするとインフィルの中心が移動します（Shift を押しながらだと 1 mm 単位）。十字が中心です。",
 target_legend:"設定の対象",make_own:"このオブジェクト専用の設定を作る",drop_own:"専用の設定を削除（共通に戻す）",
 add_by_name:"名前を入力して追加（今のシーンにないオブジェクト）",object_name:"オブジェクト名",add:"追加",
 file_hint:"（OrcaSlicer の設定画面では、ファイルのドラッグ&ドロップは使えません）",
 paste_summary:"SVGのテキストを直接貼り付ける",paste_apply:"貼り付けた内容を使う",
 path_summary:"ファイルのパスで指定する（スライスのたびに読み込み）",
 path_hint:"指定するとこちらが優先されます。初回のスライス時に読み取りの許可を求められます。プレビューには反映されません。",
 placement:"配置",offset_x:"中心オフセット X (mm)",offset_y:"中心オフセット Y (mm)",scale:"拡大率",
 rotation:"回転 (度, 反時計回り)",anchor:"SVGの基準点",anchor_bbox:"描画範囲の中心",anchor_doc:"用紙の中心",
 anchor_origin:"原点 (0,0)",reset_center:"中心をオブジェクト中央に戻す",
 rings:"周回",spacing:"周回の間隔 (mm, 0=充填密度から自動)",preview_density:"プレビュー用の充填密度 (%)",
 spacing_hint:"間隔0のときは「帯の幅 ÷ 充填密度」で間隔が決まります。充填密度100%では、間隔の設定に関係なく帯を隙間なく並べます。",
 band_width:"帯の幅 (mm, 0=自動)",include_lines:"線そのものにも帯を置く",max_rings:"最大周回数",
 preview_size:"プレビューの大きさ (mm)",enabled:"有効",language:"表示言語",lang_auto:"自動（OrcaSlicer の言語）",
 save:"保存",restore:"初期値に戻す",
 not_svg:"SVGとして読めません",lines_n:"{n} 本の線",no_svg:"SVG未設定",size_after:"配置後の大きさ {w} × {h} mm",
 spacing_now:"周回の間隔 {s} mm",band_auto:"帯の幅は自動（プレビューは {b} mm で表示）",path_wins:"パス指定が優先されます: {p}",
 disabled:"無効",note_real:"灰色の四角は「{t}」の外形（{w} × {h} mm）です。",
 note_virtual:"灰色の四角はオブジェクトの外形（プレビュー用の仮の大きさ）です。",
 all_objects:"すべてのオブジェクト（共通の設定）",has_own:"　★専用の設定",not_in_scene:"　（シーンにありません）",
 info_shared:"ここでの設定は、専用の設定がないすべてのオブジェクトに使われます。",
 info_own:"「{t}」専用の設定を編集しています。同じ名前のオブジェクトはすべてこの設定になります。",
 info_uses_shared:"「{t}」は共通の設定を使っています（表示は共通の設定）。変えるには「このオブジェクト専用の設定を作る」を押してください。",
 svg_error:"SVGを読み込めません: {e}",svg_loaded:"SVGを読み込みました（{n} 本の線）",no_save:"（OrcaSlicer外のため保存できません）",
 saved:"保存しました",own_made:"「{t}」専用の設定を作りました（共通の設定をコピー）",own_dropped:"「{t}」は共通の設定に戻りました",
 file_error:"ファイルを読めません",make_own_first:"先に「このオブジェクト専用の設定を作る」を押してください",
 drop_none:"ドロップを受け取れませんでした",drop_unreadable:"ドロップされたデータからファイルを読めませんでした（種類: {types}）。「SVG ファイルを選択…」か、SVGのテキストの貼り付けを使ってください。",
 none:"なし",read_only:"読み取り専用です"}};
var UI_LANG=__UI_LANG__;
var lang="en";
function pickLang(){var s=cfg&&cfg.language;return (s==="en"||s==="ja")?s:(I18N[UI_LANG]?UI_LANG:((navigator.language||"").toLowerCase().indexOf("ja")===0?"ja":"en"));}
function t(k,v){var s=(I18N[lang]&&I18N[lang][k])||I18N.en[k]||k;if(v)for(var n in v)s=s.split("{"+n+"}").join(v[n]);return s;}
var previewHidden=false;
try{previewHidden=localStorage.getItem("svgRingPreviewHidden")==="1";}catch(e){}
function applyPreviewToggle(){
  $("left").classList.toggle("collapsed",previewHidden);
  $("togglePreview").textContent=t(previewHidden?"show_preview":"hide_preview");
}
function applyLang(){
  lang=pickLang();document.documentElement.lang=lang;
  Array.prototype.forEach.call(document.querySelectorAll("[data-t]"),function(e){e.textContent=t(e.getAttribute("data-t"));});
  Array.prototype.forEach.call(document.querySelectorAll("[data-tp]"),function(e){e.placeholder=t(e.getAttribute("data-tp"));});
  applyPreviewToggle();
  $("preview").setAttribute("aria-label",t("drag_hint"));
  var tip=document.getElementById("pvtip");if(tip)tip.textContent=t("drag_hint");
}
var NUM=["center_offset_x_mm","center_offset_y_mm","scale","rotation_deg","ring_spacing_mm","band_width_mm","max_rings","preview_size_mm","preview_density_pct"];
var MIN_GAP=0.05;
var BOOL=["include_source_lines","enabled"];
var PX2MM=25.4/96, AUTO_BAND=0.9;
var cfg={}, lines=[], docCenter=[0,0], dirty=false, saveTimer=null;
var $=function(id){return document.getElementById(id);};
var hasOrca=typeof window.orca==="object"&&window.orca;

function status(msg,isErr){var s=$("status");s.textContent=msg||"";s.className=isErr?"hint err":"hint";}

function ensureSize(svgEl){
  var vb=svgEl.getAttribute("viewBox");
  if(!vb)return;
  var n=vb.trim().split(/[\s,]+/).map(Number);
  if(n.length!==4)return;
  if(!svgEl.hasAttribute("width"))svgEl.setAttribute("width",String(n[2]));
  if(!svgEl.hasAttribute("height"))svgEl.setAttribute("height",String(n[3]));
}

// SVG text -> polylines in mm (y up), sampled from the browser's own geometry.
function parseSvg(text){
  var doc=new DOMParser().parseFromString(text,"image/svg+xml");
  var root=doc.documentElement;
  if(!root||root.nodeName.toLowerCase()!=="svg"||doc.getElementsByTagName("parsererror").length)
    throw new Error(t("not_svg"));
  root=document.importNode(root,true);
  ensureSize(root);
  var host=$("hidden");host.innerHTML="";host.appendChild(root);
  var out=[];
  var els=root.querySelectorAll("path,line,polyline,polygon,rect,circle,ellipse");
  for(var i=0;i<els.length;i++){
    var el=els[i];
    var cs=getComputedStyle(el);
    if(cs.display==="none"||cs.visibility==="hidden")continue;
    var total;try{total=el.getTotalLength();}catch(e){continue;}
    var m=el.getCTM();if(!m)continue;
    var scale=Math.sqrt(Math.abs(m.a*m.d-m.b*m.c))||1;
    var stepUser=0.2/(PX2MM*scale);
    var n=Math.max(2,Math.ceil(total/stepUser));
    var step=total/n, cur=[], prev=null;
    for(var k=0;k<=n;k++){
      var p=el.getPointAtLength(Math.min(total,k*step));
      var x=(m.a*p.x+m.c*p.y+m.e)*PX2MM, y=-(m.b*p.x+m.d*p.y+m.f)*PX2MM;
      // A moveto inside a path has zero length, so it shows up as a jump between samples.
      if(prev&&Math.hypot(x-prev[0],y-prev[1])>step*PX2MM*scale*3+1e-6){if(cur.length)out.push(cur);cur=[];}
      cur.push([x,y]);prev=[x,y];
    }
    if(cur.length)out.push(cur);
  }
  var w=root.width&&root.width.baseVal?root.width.baseVal.value:0;
  var h=root.height&&root.height.baseVal?root.height.baseVal.value:0;
  docCenter=[w*PX2MM/2,-h*PX2MM/2];
  host.innerHTML="";
  return out;
}

function bounds(pl){
  var b=[Infinity,Infinity,-Infinity,-Infinity];
  pl.forEach(function(l){l.forEach(function(p){b[0]=Math.min(b[0],p[0]);b[1]=Math.min(b[1],p[1]);b[2]=Math.max(b[2],p[0]);b[3]=Math.max(b[3],p[1]);});});
  return b;
}

var OBJECTS=__OBJECTS__;
var OBJ_KEYS=["enabled","svg_data","svg_path","scale","rotation_deg","anchor","center_offset_x_mm","center_offset_y_mm","ring_spacing_mm","band_width_mm","include_source_lines","max_rings"];
var target="";  // "" = shared settings, else an object name
var parsedFor=null;

function own(){if(!target)return null;var o=cfg.objects&&cfg.objects[target];return (o&&typeof o==="object")?o:null;}
function isObjKey(k){return OBJ_KEYS.indexOf(k)>=0;}
function val(k){var o=own();if(o&&isObjKey(k)&&o[k]!==undefined)return o[k];return cfg[k];}
function editable(k){return !target||!isObjKey(k)||!!own();}
function put(k,v){if(!editable(k))return;var o=own();if(o&&isObjKey(k))o[k]=v;else cfg[k]=v;}
function num(k,d){var v=parseFloat(val(k));return isFinite(v)?v:d;}

function sceneObject(name){for(var i=0;i<OBJECTS.length;i++)if(OBJECTS[i].name===name)return OBJECTS[i];return null;}

function placed(){
  if(!lines.length)return [];
  var b=bounds(lines), a, anchor=val("anchor");
  if(anchor==="origin")a=[0,0];
  else if(anchor==="document_center")a=docCenter;
  else a=[(b[0]+b[2])/2,(b[1]+b[3])/2];
  var s=num("scale",1), r=num("rotation_deg",0)*Math.PI/180, c=Math.cos(r), sn=Math.sin(r);
  var ox=num("center_offset_x_mm",0), oy=num("center_offset_y_mm",0);
  return lines.map(function(l){return l.map(function(p){
    var x=(p[0]-a[0])*s, y=(p[1]-a[1])*s;
    return [x*c-y*sn+ox, x*sn+y*c+oy];
  });});
}

function render(){
  var so=target?sceneObject(target):null;
  var w=Math.max(5,num("preview_size_mm",60)), h=w, real=false;
  if(so&&so.w>0&&so.h>0){w=so.w;h=so.h;real=true;}
  var size=Math.max(w,h), pad=size*0.08;
  var band=num("band_width_mm",0);
  if(!(band>0))band=AUTO_BAND;
  var dens=Math.min(100,Math.max(1,num("preview_density_pct",15)))/100, sp=num("ring_spacing_mm",0);
  var spacing=dens>=0.999?band+MIN_GAP:(sp>0?Math.max(sp,band+MIN_GAP):Math.max(band/dens,band+MIN_GAP));
  var maxR=Math.max(1,Math.min(5000,Math.round(num("max_rings",400))));
  var inc=val("include_source_lines");
  var include=inc!==false&&inc!=="0"&&inc!=="false";
  var pl=placed();
  var d=pl.map(function(l){return l.length===1?("M"+l[0][0]+" "+l[0][1]+"h0.001"):("M"+l.map(function(p){return p[0].toFixed(3)+" "+p[1].toFixed(3);}).join("L"));}).join("");
  var cs=getComputedStyle(document.body);
  var bandColor=getComputedStyle(document.documentElement).getPropertyValue("--accent").trim()||"#009688";
  var bg=cs.backgroundColor||"#fff";
  var maxDist=size*1.5, passes=[];
  if(include)passes.push([0,band/2]);
  for(var k=1;passes.length<maxR;k++){var dd=k*spacing;if(dd-band/2>maxDist)break;passes.push([dd-band/2,dd+band/2]);}
  var g="";
  for(var i=passes.length-1;i>=0;i--){
    var inner=passes[i][0], outer=passes[i][1];
    g+='<path d="'+d+'" stroke="'+bandColor+'" stroke-width="'+(2*outer)+'"/>';
    g+='<path d="'+d+'" stroke="'+bg+'" stroke-width="'+(inner>0?2*inner:0.0001)+'"/>';
  }
  var ox=num("center_offset_x_mm",0), oy=num("center_offset_y_mm",0), cr=size*0.04;
  var en=val("enabled"), on=en===true||en==="1"||en==="true";
  $("preview").setAttribute("viewBox",(-size/2-pad)+" "+(-size/2-pad)+" "+(size+2*pad)+" "+(size+2*pad));
  $("preview").innerHTML='<title id="pvtip">'+esc(t("drag_hint"))+'</title><defs><clipPath id="obj"><rect x="'+(-w/2)+'" y="'+(-h/2)+'" width="'+w+'" height="'+h+'"/></clipPath></defs>'+
    '<rect x="'+(-w/2)+'" y="'+(-h/2)+'" width="'+w+'" height="'+h+'" fill="none" stroke="'+(cs.color||"#888")+'" stroke-opacity="0.35" stroke-width="'+(size/300)+'"/>'+
    '<g transform="scale(1,-1)" opacity="'+(on?1:0.25)+'"><g clip-path="url(#obj)" fill="none" stroke-linecap="round" stroke-linejoin="round">'+g+'</g>'+
    '<path d="'+d+'" fill="none" stroke="'+(cs.color||"#222")+'" stroke-width="'+(size/250)+'" stroke-opacity="0.8"/>'+
    '<g stroke="#e53935" stroke-width="'+(size/200)+'"><line x1="'+(ox-cr)+'" y1="'+oy+'" x2="'+(ox+cr)+'" y2="'+oy+'"/><line x1="'+ox+'" y1="'+(oy-cr)+'" x2="'+ox+'" y2="'+(oy+cr)+'"/></g></g>';
  var info=lines.length?t("lines_n",{n:lines.length}):t("no_svg");
  if(lines.length){var b=bounds(pl);info+=" / "+t("size_after",{w:(b[2]-b[0]).toFixed(1),h:(b[3]-b[1]).toFixed(1)});}
  info+=" / "+t("spacing_now",{s:spacing.toFixed(2)});
  if(!(num("band_width_mm",0)>0))info+=" / "+t("band_auto",{b:AUTO_BAND});
  if(val("svg_path"))info+=" / "+t("path_wins",{p:val("svg_path")});
  if(!on)info+=" / "+t("disabled");
  $("svginfo").textContent=info;
  $("previewnote").textContent=real?t("note_real",{t:target,w:w.toFixed(1),h:h.toFixed(1)}):t("note_virtual");
}

function fillTargets(){
  var sel=$("target"), names=[], seen={};
  OBJECTS.forEach(function(o){if(!seen[o.name]){seen[o.name]=1;names.push([o.name,true]);}});
  Object.keys(cfg.objects||{}).forEach(function(n){if(!seen[n]){seen[n]=1;names.push([n,false]);}});
  var html='<option value="">'+esc(t("all_objects"))+'</option>';
  names.forEach(function(p){
    var has=cfg.objects&&cfg.objects[p[0]];
    var label=p[0]+(has?t("has_own"):"")+(p[1]?"":t("not_in_scene"));
    html+='<option value="'+esc(p[0])+'">'+esc(label)+'</option>';
  });
  sel.innerHTML=html;
  if(target&&!seen[target])target="";
  sel.value=target;
}
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c];});}

function fillForm(){
  NUM.forEach(function(k){var v=val(k);$(k).value=v===undefined?"":v;$(k).disabled=!editable(k);});
  BOOL.forEach(function(k){var v=val(k);$(k).checked=v===true||v==="1"||v==="true";$(k).disabled=!editable(k);});
  $("anchor").value=val("anchor")||"bbox_center";
  $("language").value=(cfg.language==="en"||cfg.language==="ja")?cfg.language:"auto";$("anchor").disabled=!editable("anchor");
  $("svg_path").value=val("svg_path")||"";$("svg_path").disabled=!editable("svg_path");
  $("svgtext").value=val("svg_data")||"";
  ["file","applyText","resetCenter"].forEach(function(id){$(id).disabled=!editable("svg_data");});
  var hasOwn=!!own();
  $("makeOwn").hidden=!target||hasOwn;
  $("dropOwn").hidden=!target||!hasOwn;
  $("targetinfo").textContent=!target?t("info_shared"):hasOwn?t("info_own",{t:target}):t("info_uses_shared",{t:target});
}

function reparse(){
  var text=val("svg_data")||"";
  if(parsedFor===text)return;
  parsedFor=text;
  if(!text){lines=[];return;}
  try{lines=parseSvg(text);}catch(e){lines=[];status(t("svg_error",{e:e.message}),true);}
}

function setSvg(text){
  try{var pl=parseSvg(text);lines=pl;parsedFor=text;put("svg_data",text);put("svg_path","");
    $("svg_path").value="";status(t("svg_loaded",{n:lines.length}));}
  catch(e){status(t("svg_error",{e:e.message}),true);}
  $("svgtext").value=val("svg_data")||"";
}

function changed(){dirty=true;render();clearTimeout(saveTimer);saveTimer=setTimeout(save,600);}

function clean(o){NUM.forEach(function(k){if(o[k]!==undefined){var v=parseFloat(o[k]);if(isFinite(v))o[k]=v;}});return o;}
function save(){
  clearTimeout(saveTimer);
  if(!hasOrca){status(t("no_save"),true);return;}
  var out={};for(var k in cfg)out[k]=cfg[k];
  clean(out);
  var objs={};for(var n in (cfg.objects||{}))objs[n]=clean(JSON.parse(JSON.stringify(cfg.objects[n])));
  out.objects=objs;
  window.orca.saveConfig(out);dirty=false;status(t("saved"));
}

NUM.forEach(function(k){$(k).addEventListener("input",function(){put(k,$(k).value);changed();});});
BOOL.forEach(function(k){$(k).addEventListener("change",function(){put(k,$(k).checked);changed();});});
$("anchor").addEventListener("change",function(){put("anchor",$("anchor").value);changed();});
$("language").addEventListener("change",function(){cfg.language=$("language").value;applyLang();fillTargets();fillForm();changed();});
$("svg_path").addEventListener("input",function(){put("svg_path",$("svg_path").value.trim().replace(/^["']|["']$/g,""));changed();});
$("resetCenter").addEventListener("click",function(){put("center_offset_x_mm",0);put("center_offset_y_mm",0);fillForm();changed();});
$("save").addEventListener("click",save);
$("togglePreview").addEventListener("click",function(){
  previewHidden=!previewHidden;try{localStorage.setItem("svgRingPreviewHidden",previewHidden?"1":"0");}catch(e){}
  applyPreviewToggle();if(!previewHidden)render();});
$("restore").addEventListener("click",function(){if(hasOrca)window.orca.restoreDefaults();});
$("applyText").addEventListener("click",function(){setSvg($("svgtext").value);changed();});
$("target").addEventListener("change",function(){target=$("target").value;fillForm();reparse();render();});
$("makeOwn").addEventListener("click",function(){
  if(!target)return;cfg.objects=cfg.objects||{};
  var o={};OBJ_KEYS.forEach(function(k){o[k]=cfg[k];});cfg.objects[target]=o;
  fillTargets();fillForm();changed();status(t("own_made",{t:target}));});
$("dropOwn").addEventListener("click",function(){
  if(!target||!cfg.objects)return;delete cfg.objects[target];
  var tg=target;fillTargets();target=tg;$("target").value=tg;if($("target").value!==tg){target="";}
  fillForm();reparse();changed();status(t("own_dropped",{t:tg}));});
$("addName").addEventListener("click",function(){
  var n=$("newName").value.trim();if(!n)return;
  cfg.objects=cfg.objects||{};
  if(!cfg.objects[n]){var o={};OBJ_KEYS.forEach(function(k){o[k]=cfg[k];});cfg.objects[n]=o;}
  target=n;$("newName").value="";fillTargets();fillForm();reparse();changed();});

function readFile(f){
  if(!f)return;
  var r=new FileReader();
  r.onload=function(){setSvg(String(r.result));changed();};
  r.onerror=function(){status(t("file_error"),true);};
  r.readAsText(f);
}
$("file").addEventListener("change",function(e){readFile(e.target.files&&e.target.files[0]);e.target.value="";});
// The whole page accepts drops: a drop the page does not claim in dragover never fires.
var drop=$("drop");
function claim(e){e.preventDefault();if(e.dataTransfer)e.dataTransfer.dropEffect="copy";drop.classList.add("over");}
document.addEventListener("dragenter",claim);
document.addEventListener("dragover",claim);
document.addEventListener("dragleave",function(e){if(!e.relatedTarget)drop.classList.remove("over");});
document.addEventListener("drop",function(e){
  e.preventDefault();drop.classList.remove("over");
  if(!editable("svg_data")){status(t("make_own_first"),true);return;}
  var dt=e.dataTransfer;
  if(!dt){status(t("drop_none"),true);return;}
  var f=dt.files&&dt.files.length?dt.files[0]:null;
  if(!f&&dt.items){for(var i=0;i<dt.items.length;i++){if(dt.items[i].kind==="file"){f=dt.items[i].getAsFile();if(f)break;}}}
  if(f){readFile(f);return;}
  var text="";try{text=dt.getData("text/plain")||dt.getData("text/uri-list")||"";}catch(err){}
  if(/<svg[\s>]/i.test(text)){setSvg(text);changed();return;}
  status(t("drop_unreadable",{types:Array.prototype.join.call(dt.types||[],", ")||t("none")}),true);
});

// Drag on the preview moves the pattern center.
var pv=$("preview"), dragging=null;
function toMm(ev){var m=pv.getScreenCTM();if(!m)return null;var p=pv.createSVGPoint();p.x=ev.clientX;p.y=ev.clientY;p=p.matrixTransform(m.inverse());return [p.x,-p.y];}
pv.addEventListener("pointerdown",function(ev){
  if(!editable("center_offset_x_mm")){status(t("make_own_first"),true);return;}
  var p=toMm(ev);if(!p)return;dragging={start:p,ox:num("center_offset_x_mm",0),oy:num("center_offset_y_mm",0)};pv.setPointerCapture(ev.pointerId);pv.classList.add("drag");});
pv.addEventListener("pointermove",function(ev){if(!dragging)return;var p=toMm(ev);if(!p)return;
  var snap=ev.shiftKey?1:0.1;
  var x=+(Math.round((dragging.ox+p[0]-dragging.start[0])/snap)*snap).toFixed(2);
  var y=+(Math.round((dragging.oy+p[1]-dragging.start[1])/snap)*snap).toFixed(2);
  put("center_offset_x_mm",x);put("center_offset_y_mm",y);
  $("center_offset_x_mm").value=x;$("center_offset_y_mm").value=y;render();});
function endDrag(){if(!dragging)return;dragging=null;pv.classList.remove("drag");changed();}
pv.addEventListener("pointerup",endDrag);pv.addEventListener("pointercancel",endDrag);

function load(c){
  cfg={};var src=c||{};for(var k in src)cfg[k]=src[k];
  var defs=__DEFAULTS__;for(var d in defs)if(cfg[d]===undefined)cfg[d]=defs[d];
  if(!cfg.objects||typeof cfg.objects!=="object")cfg.objects={};
  else cfg.objects=JSON.parse(JSON.stringify(cfg.objects));
  applyLang();fillTargets();fillForm();parsedFor=null;reparse();render();
  if(hasOrca&&window.orca.getContext&&window.orca.getContext().readOnly){
    Array.prototype.forEach.call(document.querySelectorAll("input,select,button,textarea"),function(e){e.disabled=true;});
    status(t("read_only"));
  }
}
if(hasOrca){window.orca.onConfig(function(c){if(!dirty)load(c);});window.orca.onTheme&&window.orca.onTheme(function(){render();});}
else load(null);
})();
</script></body></html>
""".replace("__DEFAULTS__", json.dumps(DEFAULTS).replace("<", "\\u003c"))
