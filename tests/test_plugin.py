import json
import math
import pathlib
import sys

import numpy as np
import pytest
from shapely.geometry import LineString, Point, Polygon

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fake_orca  # noqa: E402

fake_orca.install()
sys.path.insert(0, str(HERE.parent / "svg_ring_infill"))
import svg_ring_infill as P  # noqa: E402

MM_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="20mm" height="20mm" viewBox="0 0 20 20">{}</svg>'


# ----------------------------------------------------------------- SVG parsing

def test_line_in_mm_document_is_mm_and_y_up():
    pls, center = P.parse_svg(MM_SVG.format('<line x1="0" y1="5" x2="10" y2="5" stroke="black"/>'))
    assert len(pls) == 1
    pts, closed = pls[0]
    assert not closed
    np.testing.assert_allclose(pts[0], [0, -5], atol=1e-4)
    np.testing.assert_allclose(pts[-1], [10, -5], atol=1e-4)
    np.testing.assert_allclose(center, [10, -10], atol=1e-4)


def test_circle_becomes_closed_ring_of_right_radius():
    pls, _ = P.parse_svg(MM_SVG.format('<circle cx="10" cy="10" r="3"/>'))
    pts, closed = pls[0]
    assert closed
    r = np.hypot(pts[:, 0] - 10, pts[:, 1] + 10)
    np.testing.assert_allclose(r, 3.0, atol=0.01)


def test_transform_and_multiple_subpaths():
    svg = MM_SVG.format('<g transform="translate(5,0)"><path d="M0 0 L2 0 M0 4 L2 4" stroke="k"/></g>')
    pls, _ = P.parse_svg(svg)
    assert len(pls) == 2  # the moveto starts a new line, no bridge between them
    np.testing.assert_allclose(pls[0][0][0], [5, 0], atol=1e-4)
    np.testing.assert_allclose(pls[1][0][0], [5, -4], atol=1e-4)


def test_viewbox_only_document_uses_px():
    svg = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96"><line x1="0" y1="0" x2="96" y2="0"/></svg>'
    pls, _ = P.parse_svg(svg)
    np.testing.assert_allclose(pls[0][0][-1], [25.4, 0], atol=1e-4)  # 96 px = 1 inch


def test_hidden_and_nonshape_elements_are_skipped():
    svg = MM_SVG.format('<line x1="0" y1="0" x2="1" y2="0" display="none"/><text x="1" y="1">a</text>'
                        '<rect x="1" y="1" width="2" height="2"/>')
    pls, _ = P.parse_svg(svg)
    assert len(pls) == 1 and pls[0][1]  # only the rect, closed


def test_no_svg_root_is_a_config_error():
    with pytest.raises(P.ConfigError):
        P.ensure_svg_size("<html></html>")


# ----------------------------------------------------------------- ring bands

def field_for(geom, spacing=4.0, band=0.9, include=True, extent=(-20, -20, 20, 20), max_rings=400):
    return P.RingField(geom, band, spacing, include, extent, max_rings)


def covered(field, x, y):
    p = Point(x, y)
    return any(poly.buffer(1e-6).contains(p) for poly in field.polys)


def test_bands_sit_at_multiples_of_spacing_around_the_line():
    f = field_for(LineString([(0, -30), (0, 30)]))
    for x in (0, 4, 8, -12, 16):
        assert covered(f, x, 0), x
    for x in (2, 6, -2, 10):
        assert not covered(f, x, 0), x


def test_source_band_can_be_omitted():
    f = field_for(LineString([(0, -30), (0, 30)]), include=False)
    assert not covered(f, 0, 0)
    assert covered(f, 4, 0)


def test_rings_cover_the_whole_extent():
    f = field_for(Point(0, 0), extent=(-20, -20, 20, 20))
    # farthest corner is 28.3 mm away: rings must reach it
    assert covered(f, 20, 20) or covered(f, 19.6, 19.6) or f.ring_count * 4 >= 28.3
    assert f.ring_count >= math.ceil(math.hypot(20, 20) / 4)


def test_max_rings_truncates():
    f = field_for(Point(0, 0), max_rings=3)
    assert f.ring_count == 3 and f.truncated


def test_placement_moves_center_and_rotates():
    line = LineString([(0, 0), (10, 0)])
    g = P.place(line, P.anchor_point(line, (0, 0), "bbox_center"), 2.0, 90.0, (1.0, 2.0))
    x0, y0, x1, y1 = g.bounds
    assert abs(x0 - 1.0) < 1e-9 and abs(x1 - 1.0) < 1e-9  # vertical now, at x = 1
    assert abs(y0 - (2.0 - 10.0)) < 1e-9 and abs(y1 - (2.0 + 10.0)) < 1e-9  # length 20, centred at y = 2


def test_clip_keeps_pieces_inside_region():
    f = field_for(Point(0, 0))
    region = Polygon([(-5, -5), (5, -5), (5, 5), (-5, 5)])
    pieces = f.clip(region)
    assert pieces
    for p in pieces:
        assert region.buffer(1e-6).contains(p)


def test_resolve_line_width():
    assert P.resolve_line_width("0.5", None, 0.4) == 0.5
    assert abs(P.resolve_line_width("100%", None, 0.4) - 0.4) < 1e-12
    assert abs(P.resolve_line_width("0", "0", 0.4) - 0.45) < 1e-12
    assert P.resolve_line_width(None, "0.42", 0.4) == 0.42


# ----------------------------------------------------------------- execute()

def make_object(size=20.0, layers=3, extra_top=True, density="15%", kind=None, name="Cube"):
    half = size / 2
    S = fake_orca
    kind = kind or S.SurfaceType.stInternal
    out = []
    for _ in range(layers):
        surfs = [S.Surface(kind, S.ExPolygon(S.square_mm(-half, -half, half, half)))]
        if extra_top:
            surfs.append(S.Surface(S.SurfaceType.stTop, S.ExPolygon(S.square_mm(-1, -1, 1, 1))))
        out.append(S.Layer([S.LayerRegion(surfs, {"internal_solid_infill_line_width": "0.45",
                                                  "sparse_infill_density": density})]))
    bb = tuple(int(v / S.SCALING) for v in (-half, -half, half, half))
    return S.PrintObject(out, bb, name=name)


def run(cfg, obj=None, step=fake_orca.Step.posPrepareInfill):
    cap = P.SvgRingInfill()
    cap._config_json = json.dumps(cfg)
    obj = obj or make_object()
    return cap.execute(fake_orca.Ctx(obj, step)), obj


def shapes(obj, layer=0, kind=None):
    unit = fake_orca.SCALING
    out = []
    for s in obj.layers()[layer].regions()[0].fill_surfaces.surfaces:
        if kind is None or s.surface_type == kind:
            out.extend(P.expoly_to_shapely(s.expolygon, unit))
    return out


LINE_SVG = MM_SVG.format('<line x1="10" y1="0" x2="10" y2="20" stroke="black"/>')  # vertical, x = 10


def test_execute_replaces_sparse_with_solid_rings():
    res, obj = run({"svg_data": LINE_SVG, "ring_spacing_mm": 4.0})
    assert res.status == fake_orca.PluginResult.Success, res.message
    S = fake_orca.SurfaceType
    assert not shapes(obj, kind=S.stInternal)
    solid = shapes(obj, kind=S.stInternalSolid)
    assert solid
    assert len(shapes(obj, kind=S.stTop)) == 1  # untouched
    union = solid[0].union(solid[1]) if len(solid) > 1 else solid[0]
    for s in solid[2:]:
        union = union.union(s)
    # line through the object center (x = 0): bands at x = 0, +-4, +-8
    for x in (0, 4, -4, 8, -8):
        assert union.buffer(1e-6).contains(Point(x, 3)), x
    for x in (2, -2, 6):
        assert not union.contains(Point(x, 3)), x
    area = sum(p.area for p in solid)
    assert 0.1 * 400 < area < 0.4 * 400  # ~5 bands x 0.9 mm x 20 mm of 400 mm^2
    assert "rings" in res.message


def test_center_offset_moves_the_pattern():
    res, obj = run({"svg_data": LINE_SVG, "ring_spacing_mm": 4.0, "center_offset_x_mm": 2.0})
    assert res.status == fake_orca.PluginResult.Success, res.message
    solid = shapes(obj, kind=fake_orca.SurfaceType.stInternalSolid)
    hit = lambda x: any(p.buffer(1e-6).contains(Point(x, 3)) for p in solid)  # noqa: E731
    assert hit(2) and hit(6) and hit(-2)
    assert not hit(0) and not hit(4)


def test_other_steps_are_ignored():
    res, obj = run({"svg_data": LINE_SVG}, step=fake_orca.Step.posSlice)
    assert res.status == fake_orca.PluginResult.Success
    assert shapes(obj, kind=fake_orca.SurfaceType.stInternal)


def test_disabled_does_nothing():
    res, obj = run({"svg_data": LINE_SVG, "enabled": False})
    assert shapes(obj, kind=fake_orca.SurfaceType.stInternal)


@pytest.mark.parametrize("cfg", [
    {"ring_spacing_mm": 0.5},          # no gap between 0.9 mm bands
    {"band_width_mm": 0.2},            # thinner than one line
    {"anchor": "nowhere"},
    {"scale": "abc"},
    {"svg_data": ""},
    {"svg_data": "<svg xmlns='http://www.w3.org/2000/svg'><text>x</text></svg>"},
    {"svg_path": "/nonexistent/file.svg"},
])
def test_bad_config_is_a_fatal_error(cfg):
    base = {"svg_data": LINE_SVG}
    base.update(cfg)
    res, _ = run(base)
    assert res.status == fake_orca.PluginResult.FatalError
    assert res.message.startswith("SVG Ring Infill:")


def test_svg_path_is_read(tmp_path):
    f = tmp_path / "p.svg"
    f.write_text(LINE_SVG, encoding="utf-8")
    res, obj = run({"svg_data": "", "svg_path": str(f)})
    assert res.status == fake_orca.PluginResult.Success, res.message
    assert shapes(obj, kind=fake_orca.SurfaceType.stInternalSolid)


def test_defaults_slice_out_of_the_box():
    res, obj = run({})
    assert res.status == fake_orca.PluginResult.Success, res.message
    assert shapes(obj, kind=fake_orca.SurfaceType.stInternalSolid)


def test_config_ui_is_self_contained():
    html = P.SvgRingInfill().get_config_ui()
    assert "__DEFAULTS__" not in html
    assert "</script>" in html and "<script src" not in html
    assert P.SvgRingInfill().has_config_ui()


# ----------------------------------------------------------------- density

def test_full_density_rings_the_solid_infill_densely():
    """At 100 % OrcaSlicer hands over stInternalSolid instead of stInternal."""
    S = fake_orca.SurfaceType
    obj = make_object(density="100%", kind=S.stInternalSolid)
    res, obj = run({"svg_data": LINE_SVG, "ring_spacing_mm": 4.0}, obj)
    assert res.status == fake_orca.PluginResult.Success, res.message
    solid = shapes(obj, kind=S.stInternalSolid)
    assert len(solid) > 10  # many separate bands, not one merged square
    area = sum(p.area for p in solid)
    assert area > 0.9 * 400  # densely packed
    # neighbouring bands never touch, so OrcaSlicer cannot merge them into one area
    for i, a in enumerate(solid):
        for b in solid[i + 1:]:
            assert a.distance(b) >= P.MIN_GAP_MM * 0.8
    assert len(shapes(obj, kind=S.stTop)) == 1
    assert "dense" in res.message


def test_below_full_density_leaves_solid_infill_alone():
    S = fake_orca.SurfaceType
    obj = make_object(density="50%", kind=S.stInternalSolid)
    res, obj = run({"svg_data": LINE_SVG}, obj)
    assert res.status == fake_orca.PluginResult.Success
    assert len(shapes(obj, kind=S.stInternalSolid)) == 1  # the shell square, untouched
    assert "no layer" in res.message


@pytest.mark.parametrize("density,expected", [("15%", 0.96 / 0.15), ("50%", 0.96 / 0.5), ("100%", 0.96 + P.MIN_GAP_MM)])
def test_auto_spacing_follows_density(density, expected):
    assert abs(P.ring_spacing(0.0, 0.96, P.parse_number(density)[1] / 100) - expected) < 1e-9


def test_configured_spacing_wins_below_full_density():
    assert P.ring_spacing(4.0, 0.96, 0.15) == 4.0
    assert P.ring_spacing(4.0, 0.96, 1.0) == 0.96 + P.MIN_GAP_MM


def test_auto_spacing_density_controls_fill():
    lo, _ = run({"svg_data": LINE_SVG}, make_object(density="20%"))
    hi, _ = run({"svg_data": LINE_SVG}, make_object(density="60%"))
    pct = lambda r: float(r.message.split("% of")[0].rsplit(" ", 1)[1])  # noqa: E731
    assert pct(lo) < pct(hi)


# ----------------------------------------------------------------- per-object settings

def hits(obj, xs, y=3):
    solid = shapes(obj, kind=fake_orca.SurfaceType.stInternalSolid)
    return [any(p.buffer(1e-6).contains(Point(x, y)) for p in solid) for x in xs]


def test_object_settings_override_shared_ones_by_name():
    cfg = {"svg_data": LINE_SVG, "ring_spacing_mm": 4.0,
           "objects": {"Left": {"center_offset_x_mm": 2.0}}}
    res_l, left = run(cfg, make_object(name="Left"))
    res_r, right = run(cfg, make_object(name="Right"))
    assert res_l.status == res_r.status == fake_orca.PluginResult.Success
    assert hits(left, [2, 6, 0]) == [True, True, False]    # moved by its own offset
    assert hits(right, [0, 4, 2]) == [True, True, False]   # shared settings
    assert "Left (own settings)" in res_l.message and "Right (shared settings)" in res_r.message


def test_object_can_be_disabled_on_its_own():
    cfg = {"svg_data": LINE_SVG, "objects": {"Plain": {"enabled": False}}}
    res, obj = run(cfg, make_object(name="Plain"))
    assert "disabled" in res.message
    assert shapes(obj, kind=fake_orca.SurfaceType.stInternal)


def test_object_can_have_its_own_svg():
    cross = MM_SVG.format('<line x1="0" y1="10" x2="20" y2="10" stroke="k"/>')  # horizontal line
    cfg = {"svg_data": LINE_SVG, "ring_spacing_mm": 4.0, "objects": {"H": {"svg_data": cross}}}
    _, obj = run(cfg, make_object(name="H"))
    assert hits(obj, [5], y=0) == [True] and hits(obj, [0], y=2) == [False]


def test_shared_layers_are_not_ringed_twice():
    """OrcaSlicer may let an identical object reuse another's layers: the second pass
    must leave the first object's rings alone and say why."""
    obj = make_object(name="A", density="100%", kind=fake_orca.SurfaceType.stInternalSolid)
    run({"svg_data": LINE_SVG}, obj)
    before = [p.wkt for p in shapes(obj, kind=fake_orca.SurfaceType.stInternalSolid)]
    obj._model_object.name = "B"
    res, obj = run({"svg_data": LINE_SVG, "objects": {"B": {"center_offset_x_mm": 3}}}, obj)
    assert res.status == fake_orca.PluginResult.Success
    assert [p.wkt for p in shapes(obj, kind=fake_orca.SurfaceType.stInternalSolid)] == before
    assert "reused the slices" in res.message


def test_unknown_keys_in_object_settings_are_ignored():
    cfg, own = P.config_for_object(P.merge_config(json.dumps(
        {"objects": {"X": {"preview_size_mm": 1, "scale": 2}}})), "X")
    assert own and cfg["scale"] == 2 and cfg["preview_size_mm"] == 60.0


def test_config_page_lists_scene_objects():
    fake_orca.SCENE[:] = [fake_orca.ModelObject("Left", 30, 10), fake_orca.ModelObject("Right<b>")]
    try:
        html = P.SvgRingInfill().get_config_ui()
    finally:
        fake_orca.SCENE[:] = []
    assert '"name": "Left", "w": 30.0, "h": 10.0' in html
    assert "Right\\u003cb>" in html or "Right\\u003cb\\u003e" in html or "Right\\u003cb" in html
    assert "__OBJECTS__" not in html


# ----------------------------------------------------------------- languages

@pytest.mark.parametrize("lang,word", [("en", "rings"), ("ja", "周回")])
def test_result_message_follows_language_setting(lang, word):
    res, _ = run({"svg_data": LINE_SVG, "language": lang})
    assert res.status == fake_orca.PluginResult.Success
    assert word in res.message


@pytest.mark.parametrize("lang,word", [("en", "narrower"), ("ja", "狭い")])
def test_errors_follow_language_setting(lang, word):
    res, _ = run({"svg_data": LINE_SVG, "ring_spacing_mm": 0.5, "language": lang})
    assert res.status == fake_orca.PluginResult.FatalError and word in res.message


def test_auto_language_uses_detected_ui_language(monkeypatch):
    monkeypatch.setattr(P, "_detected_lang", "ja")
    assert P.resolve_language("auto") == "ja"
    assert P.resolve_language("en") == "en"
    monkeypatch.setattr(P, "_detected_lang", None)
    monkeypatch.setattr(P, "_locale_language", lambda: None)
    assert P.resolve_language("auto") == "en"


def test_language_codes_are_normalized():
    assert P.normalize_lang("ja_JP") == "ja" and P.normalize_lang("ja-JP") == "ja"
    assert P.normalize_lang("en_US") == "en" and P.normalize_lang("de") == "en"
    assert P.normalize_lang("") is None


def test_ui_language_is_remembered_from_app_events(monkeypatch):
    """app_info() works on the UI thread only: an event delivered there is remembered
    for the slicing thread, where app_info() raises."""
    monkeypatch.setattr(P, "_detected_lang", None)
    monkeypatch.setattr(P, "_locale_language", lambda: "en")
    monkeypatch.setattr(P.orca.host, "app_info", lambda: {"language": "ja_JP"}, raising=False)
    P.SvgRingInfill().on_lifecycle_event(type("E", (), {"name": "SliceStarted"})(), None)

    def worker_thread():
        raise RuntimeError("app_info() must be called from the UI thread")
    monkeypatch.setattr(P.orca.host, "app_info", worker_thread)
    assert P.resolve_language("auto") == "ja"


def test_no_orcaslicer_file_is_read_for_the_language(monkeypatch):
    """OrcaSlicer.conf holds sign-in tokens: the plugin must never open it."""
    import builtins
    opened = []
    real_open = builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, *a, **k: opened.append(str(f)) or real_open(f, *a, **k))
    monkeypatch.setattr(P, "_detected_lang", None)
    P.resolve_language("auto")
    P.SvgRingInfill().get_config_ui()
    run({"svg_data": LINE_SVG})
    assert not opened
    src = (HERE.parent / "svg_ring_infill" / "svg_ring_infill.py").read_text(encoding="utf-8")
    assert "OrcaSlicer.conf" not in src


def test_every_message_has_both_languages():
    assert set(P.MESSAGES["en"]) == set(P.MESSAGES["ja"])
    html = P.SvgRingInfill().get_config_ui()
    assert "__UI_LANG__" not in html
    import re
    en = re.search(r"\nen:\{(.*?)\},\nja:\{", html, re.S).group(1)
    ja = re.search(r"\nja:\{(.*?)\}\};", html, re.S).group(1)
    keys = lambda s: set(re.findall(r"(?:^|,)\s*([a-z_]+):", s))  # noqa: E731
    assert keys(en) == keys(ja)
    used = set(re.findall(r'data-tp?="([a-z_]+)"', html)) | set(re.findall(r'\bt\("([a-z_]+)"', html))
    assert used <= keys(en), used - keys(en)
