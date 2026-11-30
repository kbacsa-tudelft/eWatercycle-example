import pandas as pd

from zeeland.ingest import era5


def test_area_adds_margin_in_cds_order() -> None:
    west, south, east, north = era5.DOMAIN
    assert era5.area() == [north + 1, west - 1, south - 1, east + 1]


def test_request_covers_whole_month() -> None:
    req = era5.request(pd.Period("2020-02", "M"))
    assert req["day"][-1] == "29"  # leap year
    assert len(req["time"]) == 24
    assert req["variable"] == era5.VARIABLES
