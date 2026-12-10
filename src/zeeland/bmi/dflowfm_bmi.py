"""CSDMS BMI 2.0 adapter for D-Flow FM's `libdflowfm.so` (spec Phase 4, Stage C).

The library exports the older Deltares C BMI (`unstruc_bmi.F90`): `get_var` returns a pointer
into Fortran memory, `set_var` / `set_var_slice` write through a pointer, and `update(dt)` runs
the model for dt seconds. This class maps that onto `bmipy.Bmi`, so a grpc4bmi server can serve
it from the container (`environment/Dockerfile.dflowfm`).

Self-contained on purpose (numpy, bmipy and ctypes only): the image copies this one file, not the
`zeeland` package.

Conventions:
- time in seconds since the .mdu `RefDate` (the library's own unit);
- grid 0 = flow cells (`xz`, `yz`, length `ndx`, boundary cells included), grid 1 = water level
  boundary points (`zbndz`), both of type "points";
- values are copied out of Fortran memory; `get_value_ptr` gives a read-only view.
- `set_value_at_indices` uses 0-based indices and calls `set_var_slice` once per run of
  consecutive indices.

Library-specific quirks handled here:
- the library's `update_until` is a no-op, so `update_until(t)` calls `update(t - now)`;
- names with slashes are compound fields, e.g. `gates/<id>/door_height`.
"""

import ctypes
import os
from pathlib import Path

import numpy as np
from bmipy import Bmi

LIB_PATH = os.environ.get("DFLOWFM_LIB", "/delft3d/lib/libdflowfm.so")
MAXSTRLEN = 1024
MAXDIMS = 6
DTYPES = {"double": np.float64, "int": np.int32, "float": np.float32}
CELL_VARS = ("s1", "bl", "ucx", "ucy")  # grid 0
BOUNDARY_VARS = ("zbndz",)  # grid 1
OUTPUT_VARS = CELL_VARS + BOUNDARY_VARS
INPUT_VARS = BOUNDARY_VARS
UNITS = {"s1": "m", "bl": "m", "ucx": "m s-1", "ucy": "m s-1", "zbndz": "m"}


def _load_library(path: str = LIB_PATH):
    lib = ctypes.CDLL(path)
    c_char_p, c_double, c_int, c_void_p = (
        ctypes.c_char_p,
        ctypes.c_double,
        ctypes.c_int,
        ctypes.c_void_p,
    )
    p_double, p_int = ctypes.POINTER(c_double), ctypes.POINTER(c_int)
    signatures = {
        "initialize": ([c_char_p], c_int),
        "update": ([c_double], c_int),
        "finalize": ([], c_int),
        "get_start_time": ([p_double], None),
        "get_end_time": ([p_double], None),
        "get_current_time": ([p_double], None),
        "get_time_step": ([p_double], None),
        "get_version_string": ([c_char_p], None),
        "get_var_type": ([c_char_p, c_char_p], None),
        "get_var_rank": ([c_char_p, p_int], None),
        "get_var_shape": ([c_char_p, p_int], None),
        "get_var": ([c_char_p, ctypes.POINTER(c_void_p)], None),
        "set_var": ([c_char_p, c_void_p], None),
        "set_var_slice": ([c_char_p, p_int, p_int, c_void_p], None),
        "set_compound_field": ([c_char_p, c_char_p, c_char_p, c_void_p], None),
    }
    for name, (args, res) in signatures.items():
        f = getattr(lib, name)
        f.argtypes, f.restype = args, res
    return lib


def _c(s: str) -> bytes:
    return s.encode()


def _runs(indices: np.ndarray) -> list[tuple[int, int, int]]:
    """Split indices into runs of consecutive values: (position in indices, start, count)."""
    breaks = np.flatnonzero(np.diff(indices) != 1) + 1
    starts = np.concatenate(([0], breaks))
    ends = np.concatenate((breaks, [len(indices)]))
    return [(int(a), int(indices[a]), int(b - a)) for a, b in zip(starts, ends, strict=True)]


class DflowfmBmi(Bmi):
    def __init__(self) -> None:
        self._lib = None

    # --- control -------------------------------------------------------------------------
    def initialize(self, config_file: str) -> None:
        mdu = Path(config_file).resolve()
        os.chdir(mdu.parent)  # D-Flow FM resolves input paths relative to the working directory
        self._lib = _load_library()
        buf = ctypes.create_string_buffer(_c(mdu.name), MAXSTRLEN)
        if self._lib.initialize(buf) != 0:
            raise RuntimeError(f"D-Flow FM initialize failed for {mdu}")

    def update(self) -> None:
        self._step(self.get_time_step())

    def update_until(self, time: float) -> None:
        dt = time - self.get_current_time()
        if dt > 0:
            self._step(dt)

    def _step(self, dt: float) -> None:
        if self._lib.update(ctypes.c_double(dt)) != 0:
            raise RuntimeError(f"D-Flow FM update failed at t={self.get_current_time()} s")

    def finalize(self) -> None:
        if self._lib is not None:
            self._lib.finalize()

    # --- info ----------------------------------------------------------------------------
    def get_component_name(self) -> str:
        lib = self._lib or _load_library()
        buf = ctypes.create_string_buffer(MAXSTRLEN)
        lib.get_version_string(buf)
        return buf.value.decode().strip()  # e.g. "Deltares, D-Flow FM1.2.184.Unknown"

    def get_input_item_count(self) -> int:
        return len(INPUT_VARS)

    def get_output_item_count(self) -> int:
        return len(OUTPUT_VARS)

    def get_input_var_names(self) -> tuple[str, ...]:
        return INPUT_VARS

    def get_output_var_names(self) -> tuple[str, ...]:
        return OUTPUT_VARS

    # --- variable info -------------------------------------------------------------------
    def _shape(self, name: str) -> tuple[int, ...]:
        rank, shape = ctypes.c_int(0), (ctypes.c_int * MAXDIMS)()
        self._lib.get_var_rank(_c(name), ctypes.byref(rank))
        self._lib.get_var_shape(_c(name), shape)
        return tuple(shape[: rank.value])

    def _dtype(self, name: str) -> np.dtype:
        buf = ctypes.create_string_buffer(MAXSTRLEN)
        self._lib.get_var_type(_c(name), buf)
        kind = buf.value.decode().strip()
        if kind not in DTYPES:
            raise TypeError(f"{name}: unsupported D-Flow FM type {kind!r}")
        return np.dtype(DTYPES[kind])

    def get_var_type(self, name: str) -> str:
        return str(self._dtype(name))

    def get_var_units(self, name: str) -> str:
        return UNITS.get(name, "")

    def get_var_itemsize(self, name: str) -> int:
        return self._dtype(name).itemsize

    def get_var_nbytes(self, name: str) -> int:
        return int(np.prod(self._shape(name), dtype=int)) * self.get_var_itemsize(name)

    def get_var_location(self, name: str) -> str:
        return "node"

    def get_var_grid(self, name: str) -> int:
        if name in CELL_VARS:
            return 0
        if name in BOUNDARY_VARS:
            return 1
        raise KeyError(f"{name} has no grid in this adapter")

    # --- time ----------------------------------------------------------------------------
    def _time(self, fname: str) -> float:
        t = ctypes.c_double(0.0)
        getattr(self._lib, fname)(ctypes.byref(t))
        return t.value

    def get_start_time(self) -> float:
        return self._time("get_start_time")

    def get_end_time(self) -> float:
        return self._time("get_end_time")

    def get_current_time(self) -> float:
        return self._time("get_current_time")

    def get_time_step(self) -> float:
        return self._time("get_time_step")

    def get_time_units(self) -> str:
        return "s"

    # --- values --------------------------------------------------------------------------
    def get_value_ptr(self, name: str) -> np.ndarray:
        dtype, size = self._dtype(name), int(np.prod(self._shape(name), dtype=int))
        ptr = ctypes.c_void_p()
        self._lib.get_var(_c(name), ctypes.byref(ptr))
        if not ptr.value:
            raise KeyError(f"D-Flow FM returned no data for {name}")
        buf = (ctypes.c_char * (size * dtype.itemsize)).from_address(ptr.value)
        view = np.frombuffer(buf, dtype=dtype)
        view.flags.writeable = False
        return view

    def get_value(self, name: str, dest: np.ndarray) -> np.ndarray:
        dest[:] = self.get_value_ptr(name)
        return dest

    def get_value_at_indices(self, name: str, dest: np.ndarray, inds: np.ndarray) -> np.ndarray:
        dest[:] = self.get_value_ptr(name)[np.asarray(inds)]
        return dest

    def set_value(self, name: str, src: np.ndarray) -> None:
        if "/" in name:  # compound field, e.g. gates/<id>/door_height
            var, item, field = name.split("/")
            value = np.ascontiguousarray(src, dtype=np.float64).reshape(-1)[:1]
            # D-Flow's set_compound_field only reassigns a local pointer for structures in the
            # network (DIMRset_2027.01), so write through the pointer get_var returns instead.
            ptr = ctypes.c_void_p()
            self._lib.get_var(_c(f"{var}/{item}/{field.lower()}"), ctypes.byref(ptr))
            if ptr.value:
                ctypes.c_double.from_address(ptr.value).value = float(value[0])
                return
            self._lib.set_compound_field(
                _c(var), _c(item), _c(field), value.ctypes.data_as(ctypes.c_void_p)
            )
            return
        values = np.ascontiguousarray(src, dtype=self._dtype(name))
        self._lib.set_var(_c(name), values.ctypes.data_as(ctypes.c_void_p))

    def set_value_at_indices(self, name: str, inds: np.ndarray, src: np.ndarray) -> None:
        inds = np.asarray(inds, dtype=int)
        values = np.ascontiguousarray(src, dtype=self._dtype(name))
        for pos, start, count in _runs(inds):
            chunk = np.ascontiguousarray(values[pos : pos + count])
            c_start, c_count = (ctypes.c_int * 1)(start), (ctypes.c_int * 1)(count)
            self._lib.set_var_slice(
                _c(name), c_start, c_count, chunk.ctypes.data_as(ctypes.c_void_p)
            )

    # --- grids ---------------------------------------------------------------------------
    def get_grid_type(self, grid: int) -> str:
        return "points"

    def get_grid_rank(self, grid: int) -> int:
        return 2

    def get_grid_size(self, grid: int) -> int:
        name = "s1" if grid == 0 else "zbndz"
        return int(np.prod(self._shape(name), dtype=int))

    def get_grid_node_count(self, grid: int) -> int:
        return self.get_grid_size(grid)

    def _grid_coord(self, grid: int, name: str, dest: np.ndarray) -> np.ndarray:
        if grid != 0:
            raise NotImplementedError("coordinates are only available for grid 0 (flow cells)")
        dest[:] = self.get_value_ptr(name)
        return dest

    def get_grid_x(self, grid: int, x: np.ndarray) -> np.ndarray:
        return self._grid_coord(grid, "xz", x)

    def get_grid_y(self, grid: int, y: np.ndarray) -> np.ndarray:
        return self._grid_coord(grid, "yz", y)

    def _not_points(self, *args, **kwargs):
        raise NotImplementedError("D-Flow FM grids are exposed as points")

    get_grid_shape = get_grid_spacing = get_grid_origin = get_grid_z = _not_points
    get_grid_edge_count = get_grid_face_count = get_grid_edge_nodes = _not_points
    get_grid_face_edges = get_grid_face_nodes = get_grid_nodes_per_face = _not_points
