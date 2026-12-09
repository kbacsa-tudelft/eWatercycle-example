import numpy as np
import rasterio
from affine import Affine

from zeeland.model import domain as dm
from zeeland.model.bathymetry import SOURCES


def test_edge_seeds_respect_ranges():
    y, x = np.mgrid[350:340:-1, 0:10]  # rows north to south
    seeds = dm.edge_seeds((10, 10), x, y, {"west_y": [343, 350], "north_x": [0, 4]})
    assert seeds[:, 0].tolist() == [True] * 8 + [False] * 2
    assert seeds[0, :].tolist() == [True] * 5 + [False] * 5


def test_land_blocks_flood_fill_even_below_threshold():
    bed = np.full((3, 6), -5.0)
    bed[:, 3] = 1.0  # low dike (below max level) ...
    water = np.ones_like(bed, dtype=bool)
    water[:, 3] = False  # ... but it is land (AHN), so it blocks
    seeds = np.zeros_like(water)
    seeds[:, 0] = True
    tidal = dm.tidal_cells(bed, water, seeds, 4.0)
    assert tidal[:, :3].all() and not tidal[:, 3:].any()


def _write(path, data, dtype, transform):
    with rasterio.open(
        path, "w", driver="GTiff", width=data.shape[1], height=data.shape[0], count=1,
        dtype=dtype, crs="EPSG:28992", transform=transform,
    ) as dst:  # fmt: skip
        dst.write(data.astype(dtype), 1)


def test_build_keeps_only_boundary_connected_cells(tmp_path):
    # 50 m bathymetry, 8 x 8 cells -> 4 x 4 model cells of 100 m
    bed = np.full((8, 8), 5.0)
    bed[:, :4] = -10.0  # sea along the west edge
    bed[6:, 6:] = -3.0  # isolated lake in the SE corner
    source = np.where(bed < 0, SOURCES["vaklodingen"], SOURCES["ahn"])
    t = Affine(50, 0, 0, 0, -50, 400)
    _write(tmp_path / "bed_level_nap.tif", bed, "float32", t)
    _write(tmp_path / "bed_level_source.tif", source, "uint8", t)
    cfg = {
        "crs": "EPSG:28992",
        "domain": {
            "resolution": 100,
            "max_active_level": 4.0,
            "min_wet_fraction": 0.5,
            "open_boundary": {"west_y": [0, 400], "north_x": [0, 0]},
        },
    }
    ds = dm.build(cfg, tmp_path)
    assert ds["active"].values[:, :2].all() and not ds["active"].values[:, 2:].any()
    assert ds["boundary"].values[:, 0].all() and ds["boundary"].values.sum() == 4
    assert float(ds["bed_level"].values[0, 0]) == -10.0


def test_crests_close_smoothed_dams(tmp_path, monkeypatch):
    # Sea in the west, a lake in the east, a dam between them that the survey smoothed to +2 m
    # (below max_active_level, surveyed as water): without crests the lake leaks into the domain.
    bed = np.full((8, 8), -10.0)
    bed[:, 4] = 2.0
    source = np.full(bed.shape, SOURCES["vaklodingen"])
    t = Affine(50, 0, 0, 0, -50, 400)
    _write(tmp_path / "bed_level_nap.tif", bed, "float32", t)
    _write(tmp_path / "bed_level_source.tif", source, "uint8", t)
    cfg = {
        "crs": "EPSG:28992",
        "domain": {
            "resolution": 50,
            "max_active_level": 4.0,
            "min_wet_fraction": 0.5,
            "open_boundary": {"west_y": [0, 400], "north_x": [0, 0]},
        },
    }
    assert dm.build(cfg, tmp_path)["active"].values[:, 5:].all()  # leak

    crest = np.full(bed.shape, np.nan)
    crest[:, 4] = 10.0  # AHN sees the real crest
    monkeypatch.setattr(dm, "ahn_max", lambda grid: crest)
    gap = np.zeros(bed.shape, dtype=bool)
    monkeypatch.setattr(dm, "exempt_cells", lambda grid, buffer_m, crs: gap)
    cfg["domain"]["crests"] = {"exempt_buffer": 75}
    active = dm.build(cfg, tmp_path)["active"].values
    assert active[:, :4].all() and not active[:, 4:].any()  # dam closes the lake

    gap[3, 4] = True  # an exempt opening in the dam (like the barrier) reconnects it
    assert dm.build(cfg, tmp_path)["active"].values[:, 5:].all()
