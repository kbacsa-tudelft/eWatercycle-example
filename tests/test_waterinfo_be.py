from pathlib import Path

import pytest

from zeeland.ingest import common, waterinfo_be


class FakeResponse:
    def raise_for_status(self) -> None:
        pass

    def json(self):
        return [{"data": [["2019-01-01T00:00:00.000+01:00", 59.65, 110]]}]


def test_ingest_writes_both_series(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(common, "RAW_DIR", tmp_path)
    calls = []

    def fake_get(url, params, timeout):
        calls.append(params["ts_id"])
        return FakeResponse()

    monkeypatch.setattr(waterinfo_be.requests, "get", fake_get)
    waterinfo_be.ingest()
    assert sorted(calls) == sorted(s["ts_id"] for s in waterinfo_be.SERIES.values())
    text = (tmp_path / "waterinfo_be" / "melle_q_daily.csv").read_text()
    assert "2019-01-01T00:00:00.000+01:00,59.65,110" in text

    waterinfo_be.ingest()
    assert len(calls) == 2  # idempotent
