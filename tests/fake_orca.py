"""A minimal stand-in for OrcaSlicer's embedded `orca` module.

It mirrors only the bindings svg_ring_infill.py uses, with the same names and
shapes as the 2.6.0-dev docstrings (scaled int64 coordinates, live-ish
collections), so the plugin's execute() can run under pytest.
"""
import enum
import sys
import types

import numpy as np

SCALING = 1e-6  # 1 unit = 1 nm
SCENE = []  # ModelObjects orca.host.model().objects() returns


class _Poly:
    def __init__(self, arr):
        self._a = np.asarray(arr, dtype=np.int64).reshape(-1, 2)

    def as_array(self):
        return self._a


class ExPolygon:
    def __init__(self, contour, holes=()):
        self.contour = contour if isinstance(contour, _Poly) else _Poly(contour)
        self.holes = [h if isinstance(h, _Poly) else _Poly(h) for h in holes]


class SurfaceType(enum.Enum):
    stTop = 0
    stBottom = 1
    stBottomBridge = 2
    stInternal = 3
    stInternalSolid = 4
    stInternalBridge = 5
    stInternalVoid = 6


class Surface:
    def __init__(self, surface_type, expolygon):
        self.surface_type = surface_type
        self.expolygon = ExPolygon(expolygon.contour.as_array().copy(),
                                   [h.as_array().copy() for h in expolygon.holes])
        self.thickness = -1.0
        self.bridge_angle = -1.0
        self.extra_perimeters = 0


class SurfaceCollection:
    def __init__(self, surfaces=()):
        self.surfaces = list(surfaces)

    def set(self, surfaces):
        self.surfaces = list(surfaces)


class _Region:
    def __init__(self, cfg):
        self._cfg = cfg

    def config_value(self, key):
        return self._cfg.get(key)


class LayerRegion:
    def __init__(self, surfaces, cfg):
        self.fill_surfaces = SurfaceCollection(surfaces)
        self._region = _Region(cfg)

    def region(self):
        return self._region


class Layer:
    def __init__(self, regions):
        self._regions = regions

    def regions(self):
        return self._regions


class ModelObject:
    def __init__(self, name, w=20.0, h=20.0):
        self.name = name
        self._w, self._h = w, h

    def instance_count(self):
        return 1

    def instance(self, i):
        size = (self._w, self._h, 5.0)
        return types.SimpleNamespace(bounding_box=lambda: types.SimpleNamespace(size=size))


class PrintObject:
    def __init__(self, layers, bbox, name="Cube"):
        self._layers = layers
        self._bbox = bbox
        self._model_object = ModelObject(name)

    def model_object(self):
        return self._model_object

    def layers(self):
        return self._layers

    def bounding_box(self):
        return self._bbox

    def id(self):
        return 1


class Step(enum.Enum):
    posSlice = 1
    posPrepareInfill = 2
    posInfill = 3


class PluginResult(enum.Enum):
    Success = 0
    RecoverableError = 1
    FatalError = 2


class ExecutionResult:
    def __init__(self, status, message):
        self.status, self.message = status, message

    @classmethod
    def success(cls, message=""):
        return cls(PluginResult.Success, message)

    @classmethod
    def failure(cls, status, message=""):
        return cls(status, message)


class SlicingPipelineCapabilityBase:
    _config_json = "{}"

    def get_config(self):
        return self._config_json


class Ctx:
    def __init__(self, obj, step=Step.posPrepareInfill, cfg=None):
        self.object = obj
        self.step = step
        self._cfg = cfg or {"nozzle_diameter": "0.4", "line_width": "0.42"}

    def config_value(self, key):
        return self._cfg.get(key)

    def cancelled(self):
        return False


def install():
    orca = types.ModuleType("orca")
    scene = types.SimpleNamespace(objects=lambda: SCENE)
    host = types.SimpleNamespace(ExPolygon=ExPolygon, Surface=Surface, SurfaceType=SurfaceType,
                                 model=lambda: scene)
    slicing = types.SimpleNamespace(Step=Step, SlicingPipelineCapabilityBase=SlicingPipelineCapabilityBase,
                                    unscale=lambda v: v * SCALING)
    orca.host = host
    orca.slicing = slicing
    orca.ExecutionResult = ExecutionResult
    orca.PluginResult = PluginResult
    orca.base = type("base", (), {})
    orca.plugin = lambda cls: cls
    orca.register_capability = lambda cls: None
    sys.modules["orca"] = orca
    return orca


def square_mm(x0, y0, x1, y1):
    return np.array([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], dtype=np.float64) / SCALING
