"""Raw files -> harmonised xarray objects: times in UTC, levels in m NAP, SI units.

Every function returns (dataset, history) where history lists each conversion applied.
Raw files are only read.
"""

import io
import lzma
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import xarray as xr
from pyproj import Geod, Transformer

from zeeland.ingest.common import RAW_DIR
from zeeland.master import qc

RWS_SENTINEL = 9e8  # 999999999 marks a missing RWS value
RWS_MEASURED, RWS_ESTIMATED, RWS_MISSING = "00", "25", "99"
TO_RD = Transformer.from_crs("EPSG:4258", "EPSG:28992", always_xy=True)  # ETRS89 -> RD New


def time_grid(period: dict, freq: str) -> pd.DatetimeIndex:
    """Regular UTC grid (naive, UTC implied), end exclusive."""
    return pd.date_range(period["start"], period["end"], freq=freq, inclusive="left")


def _to_utc_naive(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    return index.tz_convert("UTC").tz_localize(None)


# --- /stations ------------------------------------------------------------------------------


def load_gauge(code: str, time: pd.DatetimeIndex, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    """One RWS gauge on the full time grid: level_m, estimated, odd_code, unchecked."""
    files = sorted((raw_dir / "rws_gauges").glob(f"{code}_*.parquet"))
    df = pd.concat(pd.read_parquet(f) for f in files)
    df.index = _to_utc_naive(df.index)
    df = df[~df.index.duplicated()].sort_index().reindex(time)
    code_ = df["quality_code"]
    valid = (code_ != RWS_MISSING) & (df["water_level_cm"].abs() < RWS_SENTINEL)
    return pd.DataFrame(
        {
            "level_m": df["water_level_cm"].where(valid) / 100.0,
            "estimated": code_ == RWS_ESTIMATED,
            "odd_code": code_.notna() & ~code_.isin([RWS_MEASURED, RWS_ESTIMATED, RWS_MISSING]),
            "status": df["status"],
        },
        index=time,
    )


STATUS = {"checked": 0, "unchecked": 1, "not_delivered": 2}


def stations(
    roles: dict[str, str], period: dict, qc_cfg: dict, raw_dir: Path = RAW_DIR
) -> tuple[xr.Dataset, list[str]]:
    time = time_grid(period, "10min")
    meta = pd.read_csv(raw_dir / "rws_gauges" / "stations.csv", index_col="station_id")
    codes = list(roles)
    levels, flags, status = [], [], []
    for code in codes:
        g = load_gauge(code, time, raw_dir)
        levels.append(g["level_m"].to_numpy(dtype="float32"))
        flags.append(
            qc.flag_series(
                g["level_m"],
                interpolated=g["estimated"],
                suspect=g["odd_code"],
                spike_m=qc_cfg["spike_m"],
                spike_window=qc_cfg["spike_window"],
                flat_steps=qc_cfg["flat_steps"],
                valid_range=tuple(qc_cfg["valid_range_m"]),
            )
        )
        s = g["status"].map({"Gecontroleerd": 0, "Ongecontroleerd": 1}).fillna(2)
        status.append(s.to_numpy(dtype="int8"))

    lon, lat = meta.loc[codes, "Lon"].to_numpy(), meta.loc[codes, "Lat"].to_numpy()
    x_rd, y_rd = TO_RD.transform(lon, lat)
    ds = xr.Dataset(
        {
            "water_level": (
                ("station", "time"),
                np.stack(levels),
                {
                    "standard_name": "water_surface_height_above_reference_datum",
                    "long_name": "water level",
                    "units": "m",
                    "datum": "NAP",
                    "ancillary_variables": "water_level_qc rws_status",
                    "coordinates": "lon lat",
                },
            ),
            "water_level_qc": (("station", "time"), np.stack(flags), qc.flag_attrs("water_level")),
            "rws_status": (
                ("station", "time"),
                np.stack(status),
                {
                    "long_name": "Rijkswaterstaat validation status as delivered",
                    "flag_values": np.array(list(STATUS.values()), dtype="int8"),
                    "flag_meanings": " ".join(STATUS),
                },
            ),
            "role": (("station",), np.array([roles[c] for c in codes]), {"long_name": "role"}),
            "source": (("station",), np.array(["rws_gauge"] * len(codes)), {"long_name": "source"}),
        },
        coords={
            "station_id": (("station",), np.array(codes), {"cf_role": "timeseries_id"}),
            "station_name": (("station",), meta.loc[codes, "Naam"].to_numpy().astype(str)),
            "lon": (("station",), lon, {"standard_name": "longitude", "units": "degrees_east"}),
            "lat": (("station",), lat, {"standard_name": "latitude", "units": "degrees_north"}),
            "x_rd": (("station",), x_rd, {"long_name": "x in RD New (EPSG:28992)", "units": "m"}),
            "y_rd": (("station",), y_rd, {"long_name": "y in RD New (EPSG:28992)", "units": "m"}),
            "time": ("time", time, {"standard_name": "time"}),
        },
        attrs={"featureType": "timeSeries"},
    )
    history = [
        "rws_gauges: cm -> m (/100); MET (UTC+01:00) -> UTC; 999999999 and code 99 -> NaN; "
        f"reindexed to the 10-min grid {period['start']} to {period['end']} (exclusive), values "
        "outside dropped; RWS code 25 -> flag interpolated, codes other than 00/25/99 -> suspect; "
        f"QC spike > {qc_cfg['spike_m']} m from {qc_cfg['spike_window']}-step median, flat line "
        f">= {qc_cfg['flat_steps']} steps -> suspect; outside {qc_cfg['valid_range_m']} m -> bad",
        "rws_gauges: positions ETRS89 -> RD New (EPSG:28992) with pyproj",
    ]
    return ds, history


# --- /boundary ------------------------------------------------------------------------------


def boundary_points(line: list[list[float]], spacing_km: float) -> tuple[np.ndarray, np.ndarray]:
    """Points along a polyline (lon, lat vertices) at most spacing_km apart, vertices included."""
    geod = Geod(ellps="WGS84")
    lons, lats = [line[0][0]], [line[0][1]]
    for (lon1, lat1), (lon2, lat2) in zip(line[:-1], line[1:], strict=True):
        length_km = geod.inv(lon1, lat1, lon2, lat2)[2] / 1000.0
        n_inner = int(np.ceil(length_km / spacing_km)) - 1
        for lon, lat in geod.npts(lon1, lat1, lon2, lat2, n_inner):
            lons.append(lon)
            lats.append(lat)
        lons.append(lon2)
        lats.append(lat2)
    return np.array(lons), np.array(lats)


def check_wet(lon: np.ndarray, lat: np.ndarray, raw_dir: Path = RAW_DIR) -> np.ndarray:
    """EMODnet bed elevation (m LAT) at the points; raises if any point is on land."""
    with rasterio.open(raw_dir / "emodnet" / "emodnet__mean_2022.tif") as r:
        z = np.array([v[0] for v in r.sample(zip(lon, lat, strict=True))], dtype=float)
    if np.any(z >= 0):
        raise ValueError(f"Boundary points on land (EMODnet >= 0 m): {np.flatnonzero(z >= 0)}")
    return z


def nearest_gtsm(lon: np.ndarray, lat: np.ndarray, raw_dir: Path = RAW_DIR):
    """(index into GTSM stations, GTSM station id, distance km) of the nearest point per input."""
    first = sorted((raw_dir / "gtsm").glob("gtsm_*.nc"))[0]
    with xr.open_dataset(first) as g:
        gx, gy = g["station_x_coordinate"].values, g["station_y_coordinate"].values
        ids = g["stations"].values
    geod = Geod(ellps="WGS84")
    idx, dist = [], []
    for x, y in zip(lon, lat, strict=True):
        d = geod.inv(np.full_like(gx, x), np.full_like(gy, y), gx, gy)[2] / 1000.0
        idx.append(int(np.argmin(d)))
        dist.append(float(np.min(d)))
    return np.array(idx), ids[idx], np.array(dist)


def gtsm_series(indices: np.ndarray, time: pd.DatetimeIndex, raw_dir: Path = RAW_DIR):
    """GTSM water level (m, model MSL) at the given station indices on `time`: (time, point)."""
    unique = sorted(set(indices.tolist()))
    parts = []
    for f in sorted((raw_dir / "gtsm").glob("gtsm_*.nc")):
        with xr.open_dataset(f) as g:
            parts.append(g["waterlevel"].isel(stations=unique).load().to_pandas())
    frame = pd.concat(parts)
    frame.columns = unique
    frame = frame[~frame.index.duplicated()].reindex(time)
    return frame[list(indices)].to_numpy()


def gtsm_nap_offset(gauge_levels: dict[str, pd.Series], gtsm_at_gauges: dict[str, np.ndarray]):
    """Mean(measured gauge - GTSM) per gauge and their average (m): GTSM MSL -> NAP offset."""
    per_gauge = {}
    for code, obs in gauge_levels.items():
        model = pd.Series(gtsm_at_gauges[code], index=obs.index)
        ok = obs.notna() & model.notna()
        per_gauge[code] = float((obs[ok] - model[ok]).mean())
    return float(np.mean(list(per_gauge.values()))), per_gauge


def _fes_files(folder: Path):
    """(constituent, NetCDF bytes) per constituent, as AVISO delivers them: FES2014 as one
    .tar.xz archive, FES2022 as one .nc.xz file per constituent (plus a mask, skipped)."""
    archives = sorted(folder.glob("*.tar.xz"))
    if archives:
        with tarfile.open(archives[0], mode="r|xz") as tar:
            for member in tar:
                if member.name.endswith(".nc"):
                    yield Path(member.name).stem, tar.extractfile(member).read()
        return
    for f in sorted(folder.glob("*.nc.xz")):
        if not f.name.startswith("mask"):
            yield f.name.split("_")[0], lzma.decompress(f.read_bytes())


def fes_constituents(
    lon: np.ndarray, lat: np.ndarray, version: str, raw_dir: Path = RAW_DIR
) -> tuple[xr.Dataset, list[str]]:
    """Amplitude (m) and Greenwich phase lag (deg) per constituent at the points.

    Streams the AVISO archive; bilinear interpolation of the complex amplitude a*exp(i*g).
    """
    target = {
        "lon": xr.DataArray(lon % 360, dims="bnd_point"),
        "lat": xr.DataArray(lat, dims="bnd_point"),
    }
    names, amps, phases = [], [], []
    for name, data in _fes_files(raw_dir / "fes" / version):
        with xr.open_dataset(io.BytesIO(data), engine="h5netcdf") as ds:
            box = ds[["amplitude", "phase"]].sel(
                lon=slice(lon.min() % 360 - 0.2, lon.max() % 360 + 0.2),
                lat=slice(lat.min() - 0.2, lat.max() + 0.2),
            )
            if box["amplitude"].attrs.get("units") != "cm":
                raise ValueError(f"Unexpected FES amplitude units in {name}")
            z = box["amplitude"] * np.exp(1j * np.deg2rad(box["phase"]))
            zi = (np.real(z).interp(target) + 1j * np.imag(z).interp(target)).values
        names.append(name.upper())
        amps.append(np.abs(zi) / 100.0)
        phases.append(np.rad2deg(np.angle(zi)) % 360.0)
    order = np.argsort(names)
    ds = xr.Dataset(
        {
            "tide_amplitude": (
                ("bnd_point", "constituent"),
                np.array(amps)[order].T.astype("float32"),
                {"long_name": f"{version.upper()} tidal elevation amplitude", "units": "m"},
            ),
            "tide_phase": (
                ("bnd_point", "constituent"),
                np.array(phases)[order].T.astype("float32"),
                {
                    "long_name": f"{version.upper()} tidal elevation Greenwich phase lag (UTC)",
                    "units": "degree",
                },
            ),
        },
        coords={"constituent": ("constituent", np.array(names)[order].astype(str))},
    )
    history = [
        f"{version}: amplitude cm -> m (/100); bilinear interpolation of a*exp(i*g) to the "
        "boundary points; relative to mean sea level (no NAP offset applied to constituents)"
    ]
    return ds, history


# --- /meteo, /discharge ---------------------------------------------------------------------

ERA5_NAMES = {
    "u10": ("eastward_wind", "m s-1", "10 m eastward wind"),
    "v10": ("northward_wind", "m s-1", "10 m northward wind"),
    "msl": ("air_pressure_at_mean_sea_level", "Pa", "mean sea-level pressure"),
}


def meteo(period: dict, raw_dir: Path = RAW_DIR) -> tuple[xr.Dataset, list[str]]:
    files = sorted((raw_dir / "era5").glob("era5_*.nc"))
    ds = xr.open_mfdataset(
        files, combine="by_coords", data_vars="minimal", coords="minimal", compat="override"
    )
    ds = ds.drop_vars(["expver", "number"], errors="ignore").rename(
        {"valid_time": "time", "latitude": "lat", "longitude": "lon"}
    )
    ds = ds.sortby("lat").sel(time=slice(period["start"], None))
    ds = ds.sel(time=ds["time"] < np.datetime64(period["end"]))
    out = xr.Dataset(coords={"time": ds["time"], "lat": ds["lat"], "lon": ds["lon"]})
    for raw, (name, units, long_name) in ERA5_NAMES.items():
        if ds[raw].attrs.get("units") not in (units, units.replace("s-1", "s**-1")):
            raise ValueError(f"Unexpected ERA5 units for {raw}: {ds[raw].attrs.get('units')}")
        out[name] = ds[raw].astype("float32").load()
        out[name].attrs = {"standard_name": name, "units": units, "long_name": long_name}
    out["time"].attrs = {"standard_name": "time"}
    out["lat"].attrs = {"standard_name": "latitude", "units": "degrees_north"}
    out["lon"].attrs = {"standard_name": "longitude", "units": "degrees_east"}
    ds.close()
    history = [
        "era5: u10/v10/msl renamed to CF standard names (units unchanged: m s-1, Pa); "
        "latitude sorted ascending; times already UTC"
    ]
    return out, history


DISCHARGE = {
    "melle": ("melle_q_daily.csv", "Melle (Zeeschelde, tidal limit), measured"),
    "schelle_calc": (
        "schelle_calc_q_daily.csv",
        "Schelle (Zeeschelde), computed incl. tributaries",
    ),
}


def discharge(period: dict, raw_dir: Path = RAW_DIR) -> tuple[xr.Dataset, list[str]]:
    """Daily means; the UTC+1 calendar day selects the period, time stored in UTC."""
    series, codes = [], []
    for file, _ in DISCHARGE.values():
        df = pd.read_csv(raw_dir / "waterinfo_be" / file)
        # Stamps are 00:00+01:00 in winter and 01:00+02:00 in summer: always 23:00 UTC, i.e.
        # fixed UTC+1 days written in Brussels local time.
        utc = pd.DatetimeIndex(pd.to_datetime(df["time"], format="ISO8601", utc=True))
        day = (utc + pd.Timedelta("1h")).tz_localize(None).normalize()
        keep = (day >= pd.Timestamp(period["start"])) & (day < pd.Timestamp(period["end"]))
        idx = utc[keep].tz_localize(None)
        series.append(pd.Series(df.loc[keep, "discharge_m3s"].to_numpy(), index=idx))
        codes.append(pd.Series(df.loc[keep, "quality_code"].to_numpy(), index=idx))
    time = series[0].index.union(series[1].index)
    q = np.stack([s.reindex(time).to_numpy(dtype="float32") for s in series])
    c = np.stack([s.reindex(time).fillna(-1).to_numpy(dtype="int16") for s in codes])
    ds = xr.Dataset(
        {
            "water_volume_transport_in_river_channel": (
                ("station", "time"),
                q,
                {
                    "standard_name": "water_volume_transport_in_river_channel",
                    "units": "m3 s-1",
                    "cell_methods": "time: mean (interval: 1 day)",
                    "ancillary_variables": "source_quality_code",
                },
            ),
            "source_quality_code": (
                ("station", "time"),
                c,
                {"long_name": "KiWIS quality code as delivered (-1: no value)"},
            ),
        },
        coords={
            "station_id": (("station",), np.array(list(DISCHARGE)), {"cf_role": "timeseries_id"}),
            "station_name": (("station",), np.array([v[1] for v in DISCHARGE.values()])),
            "time": ("time", time, {"standard_name": "time"}),
        },
        attrs={"featureType": "timeSeries"},
    )
    history = [
        "waterinfo_be: daily-mean timestamps (00:00+01:00 winter, 01:00+02:00 summer as "
        "delivered) -> UTC, always 23:00 the day before; period selected on the UTC+1 day; "
        "values unchanged (m3 s-1)"
    ]
    return ds, history
