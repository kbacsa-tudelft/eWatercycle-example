"""Tests for the D-Flow FM grid and case helpers (no D-Flow FM run)."""

from pathlib import Path

import meshkernel as mkl
import numpy as np
import pandas as pd
import pytest

from zeeland.model.dflowfm import obs_points, series_forcing, snap_to_edges
from zeeland.model.mesh import enclosed, face_neighbours


def square_mesh(n: int) -> mkl.Mesh2d:
    mk = mkl.MeshKernel(projection=mkl.ProjectionType.CARTESIAN)
    mk.mesh2d_make_rectangular_mesh(
        mkl.MakeGridParameters(num_columns=n, num_rows=n, block_size_x=1.0, block_size_y=1.0)
    )
    return mk.mesh2d_get()


def test_face_neighbours_on_grid():
    mesh = square_mesh(3)
    pairs = face_neighbours(mesh)
    assert len(pairs) == 12  # 3 x 3 cells: 2 * 3 * 2 shared edges
    counts = np.bincount(pairs.ravel(), minlength=9)
    centre = int(np.argmin((mesh.face_x - 1.5) ** 2 + (mesh.face_y - 1.5) ** 2))
    assert counts[centre] == 4
    assert sorted(set(counts)) == [2, 3, 4]


def test_enclosed_only_inner_pockets():
    mesh = square_mesh(3)
    centre = int(np.argmin((mesh.face_x - 1.5) ** 2 + (mesh.face_y - 1.5) ** 2))
    corner = int(np.argmin(mesh.face_x + mesh.face_y))
    keep = np.ones(9, dtype=bool)
    keep[[centre, corner]] = False
    out = enclosed(mesh, keep)
    assert out[centre] and not out[corner]
    assert not enclosed(mesh, keep, max_faces=0).any()


def test_snap_to_edges():
    extent = {"xmin": -20000, "ymax": 432000}
    open_boundary = {"west_y": [362000, 432000], "north_x": [-20000, 60000]}
    pts = np.array([[-19900.0, 364000.0], [-19950.0, 431900.0], [10000.0, 431800.0],
                    [54000.0, 431900.0]])  # fmt: skip
    out = snap_to_edges(pts, extent, open_boundary)
    np.testing.assert_array_equal(
        out, [[-20000, 362000], [-20000, 431900], [10000, 432000], [60000, 432000]]
    )


def test_series_forcing_seconds_since_reference():
    ref = pd.Timestamp("2019-03-01")
    times = pd.date_range("2019-02-28 23:00", periods=3, freq="1h")
    f = series_forcing("p1", "waterlevelbnd", "m", ref, times, [0.1, 0.25, -0.3])
    assert f["quantityunitpair"][0]["unit"] == "seconds since 2019-03-01 00:00:00"
    assert f["datablock"] == [[-3600.0, 0.1], [0.0, 0.25], [3600.0, -0.3]]


def test_obs_points_nearest_deep_cell():
    fx, fy = np.array([0.0, 100.0, 200.0]), np.zeros(3)
    fz = np.array([-1.0, -5.0, -6.0])  # first cell too shallow
    ox, oy = obs_points(fx, fy, fz, [10.0], [0.0], max_bed=-3.0)
    assert (ox[0], oy[0]) == (100.0, 0.0)


GATES_FILE = Path(__file__).parents[1] / "data/raw/structures/osm/oosterscheldekering_gates.geojson"


@pytest.mark.skipif(
    not GATES_FILE.exists(), reason="needs data/raw (python -m zeeland.ingest.osm_barrier)"
)
def test_barrier_geometry_and_values():
    from shapely.geometry import LineString

    from zeeland.model.dflowfm import barrier

    dams, gates = barrier("EPSG:28992")
    assert [g.id for g in gates] == ["osk_hammen", "osk_schaar", "osk_roompot"]
    assert [g.crestwidth for g in gates] == [15 * 39.5, 16 * 39.5, 31 * 39.5]
    assert all(g.crestlevel == -7.17 and g.gateopeningwidth == 0.0 for g in gates)
    assert all(g.upstream1width == g.downstream2width == 1e10 for g in gates)
    assert [g.gateloweredgelevel for g in gates] == [0.8, 1.0, 1.0]
    # Dams and gate spans tile the axis: lengths add up, and no dam crosses a gate span.
    dam_lines = [LineString(xy) for xy in dams.values()]
    gate_lines = [LineString(list(zip(g.xcoordinates, g.ycoordinates, strict=True))) for g in gates]
    total = sum(line.length for line in dam_lines + gate_lines)
    assert 10_300 < total < 10_500  # the N57 axis from Noord-Beveland to Schouwen
    for d in dam_lines:
        for g in gate_lines:
            assert d.intersection(g).length < 1e-6
