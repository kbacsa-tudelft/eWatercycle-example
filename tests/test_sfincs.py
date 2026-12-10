import numpy as np
import pytest
import xarray as xr

from zeeland.model.sfincs import boundary_series, grid_inputs


def _domain():
    active = np.array([[1, 1, 0], [1, 1, 1]], dtype="int8")  # row 0 = north
    boundary = np.array([[1, 0, 0], [0, 0, 0]], dtype="int8")
    bed = np.array([[-5.0, -4.0, np.nan], [-3.0, -2.0, -1.0]])
    return xr.Dataset(
        {
            "active": (("y", "x"), active),
            "boundary": (("y", "x"), boundary),
            "bed_level": (("y", "x"), bed),
        },
        coords={"y": [300.0, 100.0], "x": [100.0, 300.0, 500.0]},
        attrs={"resolution_m": 200},
    )


def test_grid_inputs_flip_rows_to_south_first():
    keys, bed, mask = grid_inputs(_domain())
    assert (keys["x0"], keys["y0"], keys["mmax"], keys["nmax"]) == (0.0, 0.0, 3, 2)
    assert mask.tolist() == [[1, 1, 1], [2, 1, 0]]  # first row is the southern one
    assert bed[1, 0] == -5.0 and bed[1, 2] == 0.0  # inactive cells get a finite value


def test_boundary_series_drops_incomplete_steps_and_checks_gaps():
    t = np.array(["2019-03-01T00:00", "2019-03-01T00:10", "2019-03-01T00:20"], "M8[ns]")
    wl = np.array([[1.0, np.nan, 1.2], [2.0, 2.1, 2.2]])
    bnd = xr.Dataset(
        {"water_level": (("bnd_point", "time"), wl)},
        coords={"time": t, "lon": ("bnd_point", [3.0, 3.1]), "lat": ("bnd_point", [51.5, 51.5])},
    )
    points, series = boundary_series(bnd, "EPSG:28992")
    assert points.shape == (2, 2) and series.sizes["time"] == 2
    with pytest.raises(ValueError, match="gaps"):
        boundary_series(bnd, "EPSG:28992", max_gap="10min")


def test_obs_points_skip_shallow_and_inactive_cells():
    from zeeland.model.sfincs import obs_points

    d = _domain()  # (100, 300) active at -5; (300, 300) active at -4; south row shallower
    x, y = obs_points(d, [290.0], [110.0], max_bed=-3.5)  # nearest cell (300, 100) is -2 m
    assert (x[0], y[0]) == (300.0, 300.0)


def test_provenance_boundary_text_comes_from_the_case(tmp_path):
    import pytest

    sr = pytest.importorskip("zeeland.model.sfincs_run", exc_type=ImportError)
    from zeeland.model.sfincs import BOUNDARY_FILE, BOUNDARY_TEXT

    assert sr.boundary_text(tmp_path).startswith("unknown")  # case from before the file
    (tmp_path / BOUNDARY_FILE).write_text(BOUNDARY_TEXT["tide"] + "\n")
    assert sr.boundary_text(tmp_path).startswith("tide only: FES2014")
