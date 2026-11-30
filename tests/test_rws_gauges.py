from pathlib import Path

import pandas as pd
import pytest

from zeeland.ingest import common, rws_gauges


def fake_locations() -> pd.DataFrame:
    base = {
        "Grootheid.Code": "WATHTE",
        "Hoedanigheid.Code": "NAP",
        "Compartiment.Code": "OW",
        "Naam": "Vlissingen",
        "Lat": 51.44,
        "Lon": 3.6,
        "Coordinatenstelsel": "ETRS89",
        "Eenheid.Code": "cm",
    }
    rows = [
        {**base, "ProcesType": "meting", "Groepering.Code": None},
        {**base, "ProcesType": "meting", "Groepering.Code": "GETETM2"},  # extremes
        {**base, "ProcesType": "astronomisch", "Groepering.Code": None},
    ]
    return pd.DataFrame(rows, index=pd.Index(["vlissingen"] * 3, name="Code"))


def fake_measurements(location, start, end) -> pd.DataFrame:
    idx = pd.date_range(start, periods=3, freq="10min", tz="UTC+01:00")
    return pd.DataFrame(
        {
            "Meetwaarde.Waarde_Numeriek": [10.0, 20.0, 30.0],
            "WaarnemingMetadata.Kwaliteitswaardecode": ["00"] * 3,
            "WaarnemingMetadata.Statuswaarde": ["Gecontroleerd"] * 3,
            "Other": [1, 2, 3],
        },
        index=idx,
    )


def test_select_locations_keeps_measured_series_only() -> None:
    sel = rws_gauges.select_locations(fake_locations())
    assert len(sel) == 1
    assert sel.iloc[0]["ProcesType"] == "meting"


def test_ingest_writes_raw_and_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(rws_gauges.ddlpy, "locations", fake_locations)
    calls = []

    def measurements(*args):
        calls.append(args)
        return fake_measurements(*args)

    monkeypatch.setattr(rws_gauges.ddlpy, "measurements", measurements)

    rws_gauges.ingest(["vlissingen"], 2019, 2019)
    df = pd.read_parquet(tmp_path / "rws_gauges" / "vlissingen_2019.parquet")
    assert list(df.columns) == ["water_level_cm", "quality_code", "status"]
    assert str(df.index.tz) == "UTC+01:00"  # kept as delivered
    assert (tmp_path / "rws_gauges" / "SOURCE.md").exists()
    assert (tmp_path / "rws_gauges" / "stations.csv").exists()

    rws_gauges.ingest(["vlissingen"], 2019, 2019)
    assert len(calls) == 1  # second run skips the unchanged file


def test_ingest_rejects_unknown_station(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    monkeypatch.setattr(rws_gauges.ddlpy, "locations", fake_locations)
    with pytest.raises(ValueError, match="nowhere"):
        rws_gauges.ingest(["nowhere"], 2019, 2019)
