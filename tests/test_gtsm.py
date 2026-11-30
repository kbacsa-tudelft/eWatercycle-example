import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from zeeland.ingest import gtsm


def fake_month() -> xr.Dataset:
    x = np.array([0.0, 3.0, 4.0, 10.0])  # 0 and 10 are outside domain + margin
    y = np.array([51.5, 51.5, 51.2, 51.5])
    t = pd.date_range("2018-01-01", periods=3, freq="10min")
    return xr.Dataset(
        {"waterlevel": (("time", "stations"), np.arange(12.0).reshape(3, 4))},
        coords={
            "time": t,
            "stations": np.arange(4),
            "station_x_coordinate": ("stations", x),
            "station_y_coordinate": ("stations", y),
        },
    )


def test_subset_keeps_points_in_domain_plus_margin() -> None:
    sub = gtsm.subset(fake_month())
    assert sub["stations"].values.tolist() == [1, 2]


def test_subset_zip_writes_subset_and_cleans_up(tmp_path: Path) -> None:
    nc = tmp_path / "reanalysis_waterlevel_10min_2018_01_v3.nc"
    fake_month().to_netcdf(nc)
    zip_path = tmp_path / "gtsm_2018_01.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.write(nc, nc.name)
    nc.unlink()

    dest = tmp_path / "gtsm_2018_01.nc"
    gtsm.subset_zip(zip_path, dest)
    with xr.open_dataset(dest) as out:
        assert out.sizes["stations"] == 2
        assert "cut to model domain" in out.attrs["history"]
    assert not nc.exists()  # extracted file removed


def test_request_is_10min_reanalysis_v3() -> None:
    req = gtsm.request(pd.Period("2019-01", "M"))
    assert req["temporal_aggregation"] == ["10_min"]
    assert req["version"] == ["v3"]
