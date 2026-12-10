import matplotlib as mpl
import numpy as np
from affine import Affine
from pyproj import Transformer

from zeeland.analysis.webmap import BED_CMAP, BED_NORM, to_web_png


def test_to_web_png_bounds_and_transparency(tmp_path):
    # 4 x 4 cells of 1 km near Vlissingen in RD New; one NaN cell must be transparent
    data = np.arange(16, dtype="float32").reshape(4, 4) - 8
    data[0, 0] = np.nan
    t = Affine(1000, 0, 30000, 0, -1000, 389000)
    bounds = to_web_png(data, t, "EPSG:28992", lambda a: BED_CMAP(BED_NORM(a)), tmp_path / "x.png")
    (south, west), (north, east) = bounds
    to_ll = Transformer.from_crs("EPSG:28992", "EPSG:4326", always_xy=True)
    lon, lat = to_ll.transform([30000, 34000, 30000, 34000], [385000, 385000, 389000, 389000])
    # The Web Mercator grid is rounded to whole cells: edges within one 1 km source cell
    dlon, dlat = 0.015, 0.009  # 1 km at 51.4 N
    assert abs(west - min(lon)) < dlon and abs(east - max(lon)) < dlon
    assert abs(south - min(lat)) < dlat and abs(north - max(lat)) < dlat
    img = mpl.image.imread(tmp_path / "x.png")
    assert img[..., 3].min() == 0.0 and img[..., 3].max() == 1.0


def test_field_frames_skip_spinup_flip_rows_and_hide_dry(tmp_path):
    # SFINCS-like map output: 2 x 3 cells of 1 km, rows south to north, 3 times 12 h apart
    import json

    import pandas as pd
    import xarray as xr

    from zeeland.analysis.webmap import field_frames

    run = tmp_path / "run_x"
    (run / "model").mkdir(parents=True)
    (run / "provenance.json").write_text(json.dumps({"spinup_days": 0.5, "label": "t"}))
    cx, cy = np.meshgrid(30000 + 1000 * np.arange(4), 385000 + 1000 * np.arange(3))
    h = np.ones((3, 2, 3), "float32")
    h[:, 0, 0] = 0.0  # south-west cell dry
    xr.Dataset(
        {
            "zs": (("time", "n", "m"), np.full((3, 2, 3), 1.0, "float32")),
            "h": (("time", "n", "m"), h),
            "corner_x": (("corner_n", "corner_m"), cx.astype("float32")),
            "corner_y": (("corner_n", "corner_m"), cy.astype("float32")),
        },
        coords={"time": pd.date_range("2021-07-12", periods=3, freq="12h")},
    ).to_netcdf(run / "model" / "sfincs_map.nc")
    f = field_frames(run, tmp_path / "out")
    assert [x["time"] for x in f["frames"]] == ["2021-07-12 12:00", "2021-07-13 00:00"]
    (south, west), (north, east) = f["bounds"]
    lon, lat = Transformer.from_crs("EPSG:28992", "EPSG:4326", always_xy=True).transform(
        [30000, 33000], [385000, 387000]
    )
    assert abs(south - lat[0]) < 0.009 and abs(north - lat[1]) < 0.009
    alpha = mpl.image.imread(tmp_path / "out" / f["frames"][0]["image"])[..., 3]
    # the dry cell is south-west: transparent at the bottom left of the image, not top left
    assert alpha[-1, 0] == 0.0 and alpha[0, 0] == 1.0 and alpha[-1, -1] == 1.0
