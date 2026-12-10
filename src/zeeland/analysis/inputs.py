"""Figures of the model input data (Phase 6, "Data" page of the dashboard).

Usage: python -m zeeland.analysis.inputs
Writes reports/figures/inputs/: one PNG per figure, captions.md and inputs.json (titles and
captions for the dashboard). Reads the master dataset, data/model and data/raw; changes nothing.

Figures:
- bathymetry_sources.png: which source sets the bed level per cell, and the vaklodingen survey
  year.
- nllat.png: NLLAT2018 height of NAP above LAT, used to convert EMODnet (LAT) to NAP.
- boundary_tide.png: M2 and S2 amplitude and phase along the open boundary, FES2014 (used) vs
  GTSM (hatyan analysis of one year).
- gtsm_surge.png: GTSM non-tidal residual at the boundary points for each storm (the surge part
  of the tide_surge boundary).
- era5_<event>.png: ERA5 pressure and wind at the Vlissingen peak, and area-mean wind speed,
  direction and pressure over the storm window.
- discharge.png: Scheldt discharge at Melle and Schelle, 2018-2023, storm windows marked.
"""

import argparse
import json

import hatyan
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
import xarray as xr
from pyproj import Transformer

from zeeland.analysis import storms
from zeeland.analysis.figures import (
    DOMAIN,
    INK,
    INK_2,
    OBSERVED,
    OUT,
    SERIES,
    _domain_background,
    style,
)
from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import open_master, validation_stations
from zeeland.model.meteo import meteo_on_grid
from zeeland.model.tide import SETTINGS, gtsm_surge

FIG = OUT / "inputs"
BATHY = REPO_ROOT / "data" / "model" / "bathymetry"
RAW = REPO_ROOT / "data" / "raw"
RD = "EPSG:28992"
GTSM_TIDE_YEAR = 2019  # the calibration year
SOURCE_COLORS = {"vaklodingen": SERIES[0], "ahn": SERIES[1], "emodnet": SERIES[2]}


def _extent(transform, shape) -> tuple:
    left, top = transform * (0, 0)
    right, bottom = transform * (shape[1], shape[0])
    return (left, right, bottom, top)


def _domain_outline(ax) -> None:
    """Model domain edge as a thin line (visible over filled fields)."""
    with xr.open_dataset(DOMAIN) as d:
        ax.contour(d["x"], d["y"], d["active"], levels=[0.5], colors=INK, linewidths=0.7)


def _dates(ax) -> None:
    ax.xaxis.set_major_locator(mdates.DayLocator(interval=2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d %b"))


def bathymetry_sources(out) -> dict:
    with rasterio.open(BATHY / "bed_level_source.tif") as r:
        src, ext = r.read(1), _extent(r.transform, r.shape)
        codes = json.loads(r.tags()["description"])
    with rasterio.open(BATHY / "vaklodingen_year.tif") as r:
        year = r.read(1).astype("float32")
    year[year <= 0] = np.nan
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(14, 5.8))
    rgba = np.zeros(src.shape + (4,))
    for name, color in SOURCE_COLORS.items():
        rgba[src == codes[name]] = plt.matplotlib.colors.to_rgba(color)
    a1.imshow(rgba, extent=ext, interpolation="nearest")
    for name, color in SOURCE_COLORS.items():
        n = int((src == codes[name]).sum())
        a1.scatter([], [], marker="s", color=color, label=f"{name} ({n * 0.0025:,.0f} km2)")
    a1.legend(loc="lower right", frameon=True, facecolor="white", framealpha=1)
    a1.set_title("Bed level source per 50 m cell (priority vaklodingen > AHN > EMODnet)")
    im = a2.imshow(year, extent=ext, cmap="cividis", interpolation="nearest")
    fig.colorbar(im, ax=a2, shrink=0.7, label="Survey year")
    a2.set_title("Vaklodingen: year of the latest survey used (since 2000)")
    for ax in (a1, a2):
        ax.set_aspect("equal")
        ax.set_xlabel("x RD New (m)")
        ax.set_ylabel("y RD New (m)")
        ax.grid(False)
    fig.savefig(out / "bathymetry_sources.png")
    plt.close(fig)
    yrs = year[np.isfinite(year)]
    return {
        "title": "Bathymetry sources",
        "caption": "Source of the merged bed level per 50 m cell (vaklodingen, AHN, EMODnet; "
        "data/model/bathymetry) and the survey year of the vaklodingen cells "
        f"({int(yrs.min())}-{int(yrs.max())}, median {int(np.median(yrs))}).",
    }


def nllat(out) -> dict:
    pts = pd.read_csv(RAW / "nllat" / "nllat2018_points.csv")
    x, y = Transformer.from_crs("EPSG:4326", RD, always_xy=True).transform(pts.lon, pts.lat)
    fig, ax = plt.subplots(figsize=(8, 6.8))
    _domain_background(ax)
    sc = ax.scatter(x, y, c=pts.nap_above_lat_m, s=2, cmap="viridis", linewidths=0)
    fig.colorbar(sc, ax=ax, shrink=0.6, label="NAP above LAT (m)")
    ax.set_xlim(-25_000, 100_000)
    ax.set_ylim(330_000, 437_000)
    ax.set_title("NLLAT2018: height of NAP above LAT (EMODnet LAT -> NAP conversion)")
    fig.savefig(out / "nllat.png")
    plt.close(fig)
    return {
        "title": "NLLAT2018 (LAT to NAP)",
        "caption": f"NLLAT2018 points ({len(pts):,}; data/raw/nllat): NAP lies "
        f"{pts.nap_above_lat_m.min():.2f}-{pts.nap_above_lat_m.max():.2f} m above LAT over the "
        "area. EMODnet depths (LAT) become NAP by subtracting this, linear between the points "
        "and nearest outside them. There are no points in Belgian waters (south-west of the "
        "domain), so the nearest Dutch value is used there. Light blue: model domain.",
    }


def gtsm_constituents(wl: xr.DataArray, year: int, names=("M2", "S2")) -> pd.DataFrame:
    """hatyan amplitude and phase of GTSM at every boundary point (hourly values, one year)."""
    rows = []
    for p in range(wl.sizes["bnd_point"]):
        s = wl.isel(bnd_point=p).sel(time=str(year)).to_series().dropna()
        s = s[s.index.minute == 0]
        ts = pd.DataFrame({"values": s.to_numpy()}, index=s.index.tz_localize("UTC"))
        c = hatyan.analysis(ts, "year", **SETTINGS)
        rows.append({f"{n}_{k}": float(c.loc[n, col]) for n in names
                     for k, col in (("amp", "A"), ("phase", "phi_deg"))})  # fmt: skip
    return pd.DataFrame(rows)


def boundary_tide(out) -> dict:
    b = open_master()["boundary"].to_dataset()
    gtsm = gtsm_constituents(b["water_level"], GTSM_TIDE_YEAR)
    pts = b["bnd_point"].values
    fig, axes = plt.subplots(2, 2, figsize=(12, 6.5), sharex=True)
    for j, c in enumerate(("M2", "S2")):
        fes_a = b["tide_amplitude"].sel(constituent=c).values
        fes_p = b["tide_phase"].sel(constituent=c).values
        axes[0, j].plot(pts, fes_a, "o-", color=SERIES[0], label="FES2014 (used)")
        axes[0, j].plot(pts, gtsm[f"{c}_amp"], "s--", color=SERIES[1],
                        label=f"GTSM {GTSM_TIDE_YEAR} (hatyan)")  # fmt: skip
        axes[0, j].set_ylabel(f"{c} amplitude (m)")
        axes[0, j].set_title(f"{c} along the open boundary")
        axes[1, j].plot(pts, fes_p, "o-", color=SERIES[0])
        axes[1, j].plot(pts, gtsm[f"{c}_phase"], "s--", color=SERIES[1])
        axes[1, j].set_ylabel(f"{c} phase (deg, UTC)")
        axes[1, j].set_xlabel("Boundary point (0 = Belgian coast; 7 = NW corner; 15 = north-east)")
    axes[0, 0].legend()
    fig.tight_layout()
    fig.savefig(out / "boundary_tide.png")
    plt.close(fig)
    ratio = gtsm["M2_amp"].to_numpy() / b["tide_amplitude"].sel(constituent="M2").values
    return {
        "title": "Boundary tide: FES2014 vs GTSM",
        "caption": "M2 and S2 amplitude and Greenwich phase at the 16 boundary points: FES2014 "
        f"(master /boundary, used by the model) and GTSM {GTSM_TIDE_YEAR} (hatyan analysis, "
        f"list 'year', nodal factors). GTSM M2 is {ratio.min():.2f}-{ratio.max():.2f} times "
        "FES2014. Against the gauges, FES2014 is a few percent low and GTSM too high "
        "(decision log); the model tide inherits the FES2014 amplitude.",
    }


def storm_windows() -> dict[str, tuple[pd.Timestamp, pd.Timestamp]]:
    """Analysis window (after spin-up) of each storm run in the master."""
    out = {}
    for event, pair in storms.event_pairs().items():
        idx = storms.model_series(pair["storm"]).index
        out[event] = (idx[0], idx[-1])
    return out


def gtsm_surge_fig(out, windows) -> dict:
    b = open_master()["boundary"].to_dataset()
    fig, axes = plt.subplots(len(windows), 1, figsize=(11, 2.8 * len(windows)), squeeze=False)
    cmap = plt.matplotlib.colormaps["viridis"]
    for ax, (event, (t0, t1)) in zip(axes[:, 0], windows.items(), strict=True):
        s = gtsm_surge(b, t0, t1 + pd.Timedelta("10min"))
        for p in range(s.sizes["bnd_point"]):
            ax.plot(s["time"], s.isel(bnd_point=p), lw=0.9, color=cmap(p / 15),
                    label=f"point {p}" if p in (0, 7, 15) else None)  # fmt: skip
        ax.set_ylabel("Surge (m)")
        ax.set_title(f"GTSM non-tidal residual at the boundary points: {event}")
        ax.margins(x=0)
    axes[0, 0].legend(ncols=3, loc="upper left")
    axes[-1, 0].set_xlabel("Time (UTC)")
    fig.tight_layout()
    fig.savefig(out / "gtsm_surge.png")
    plt.close(fig)
    return {
        "title": "GTSM surge at the boundary",
        "caption": "Surge part of the tide_surge boundary for each storm window (after spin-up): "
        "GTSM total water level minus GTSM's own hatyan tide over the year, at the 16 boundary "
        "points (colour from point 0, Belgian coast, to 15, north-east).",
    }


def vlissingen_peak(t0, t1) -> pd.Timestamp:
    st = validation_stations()
    i = list(map(str, st["station_id"].values)).index("vlissingen")
    return st["water_level"].isel(station=i).sel(time=slice(t0, t1)).to_series().idxmax()


def era5_fig(out, event, t0, t1) -> dict:
    meteo = open_master()["meteo"].to_dataset().sel(time=slice(t0, t1)).load()
    peak = vlissingen_peak(t0, t1)
    gx = np.arange(-80_000.0, 160_001.0, 10_000.0)
    gy = np.arange(500_000.0, 269_999.0, -10_000.0)
    snap = meteo_on_grid(meteo.sel(time=[peak.floor("1h")]), gx, gy, RD).isel(time=0)
    # area mean over the model domain (lat/lon box)
    box = meteo.sel(lat=slice(51.2, 51.9), lon=slice(3.0, 4.4)).mean(["lat", "lon"])
    u, v = box["eastward_wind"].to_series(), box["northward_wind"].to_series()
    speed = np.hypot(u, v)
    direction = (np.degrees(np.arctan2(-u, -v)) + 360) % 360  # nautical: coming from
    fig = plt.figure(figsize=(15, 6.2))
    ax = fig.add_axes([0.04, 0.08, 0.42, 0.84])
    p_hpa = snap["barometric_pressure"] / 100
    cs = ax.contourf(gx, gy, p_hpa, levels=15, cmap="Blues_r", alpha=0.8)
    fig.colorbar(cs, ax=ax, shrink=0.7, label="Mean sea-level pressure (hPa)")
    _domain_outline(ax)
    ax.set_aspect("equal")
    ax.set_xlabel("x RD New (m)")
    ax.set_ylabel("y RD New (m)")
    ax.grid(False)
    k = 2
    q = ax.quiver(gx[::k], gy[::k], snap["eastward_wind"][::k, ::k],
                  snap["northward_wind"][::k, ::k], color=INK, scale=500, width=0.003)  # fmt: skip
    ax.quiverkey(q, 0.80, 0.04, 20, "20 m/s", labelpos="E", coordinates="axes",
                 fontproperties={"size": 8})  # fmt: skip
    ax.set_xlim(gx[0], gx[-1])
    ax.set_ylim(gy[-1], gy[0])
    ax.set_title(f"ERA5 at the Vlissingen peak ({peak:%Y-%m-%d %H:%M} UTC), hourly field "
                 f"{peak.floor('1h'):%H:%M}")  # fmt: skip
    axes = [fig.add_axes([0.56, 0.08 + i * 0.29, 0.42, 0.24]) for i in (2, 1, 0)]
    axes[0].plot(speed.index, speed, color=SERIES[0])
    axes[0].set_ylabel("Wind speed (m/s)")
    axes[1].plot(direction.index, direction, ".", ms=3, color=SERIES[1])
    axes[1].set_ylabel("Wind from (deg)")
    axes[1].set_yticks([0, 90, 180, 270, 360])
    axes[2].plot(box["time"], box["air_pressure_at_mean_sea_level"] / 100, color=OBSERVED)
    axes[2].set_ylabel("Pressure (hPa)")
    axes[2].set_xlabel("Time (UTC)")
    axes[0].set_title(f"ERA5 mean over the model area (51.2-51.9 N, 3.0-4.4 E): {event}")
    for a in axes:
        a.axvline(peak, color=INK_2, lw=0.8, ls="--")
        a.margins(x=0)
        _dates(a)
    for a in axes[:2]:
        a.tick_params(labelbottom=False)
    fig.savefig(out / f"era5_{event}.png")
    plt.close(fig)
    return {
        "title": f"ERA5 wind and pressure: {event}",
        "caption": f"ERA5 (master /meteo, hourly) for {event}: pressure and wind (turned to the "
        "RD grid, as given to the model) at the hour of the observed Vlissingen peak; area-mean "
        f"wind speed, direction (coming from) and pressure, {t0:%Y-%m-%d} to {t1:%Y-%m-%d}. "
        f"Peak wind {speed.max():.0f} m/s, lowest pressure "
        f"{float(box['air_pressure_at_mean_sea_level'].min()) / 100:.0f} hPa (area mean).",
    }


def discharge_fig(out, windows) -> dict:
    d = open_master()["discharge"].to_dataset()
    q = d["water_volume_transport_in_river_channel"]
    fig, ax = plt.subplots(figsize=(12, 3.8))
    for i, color in zip(range(d.sizes["station"]), (SERIES[2], SERIES[0]), strict=True):
        ax.plot(d["time"], q.isel(station=i), lw=0.9, color=color,
                label=str(d["station_name"].values[i]))  # fmt: skip
    for event, (t0, t1) in windows.items():
        ax.axvspan(t0, t1, color=SERIES[1], alpha=0.25, lw=0)
        ax.annotate(event, (t0, 0.95), xycoords=("data", "axes fraction"), fontsize=7, color=INK)
    ax.set_ylabel("Discharge (m3/s, daily mean)")
    ax.set_xlabel("Time (UTC)")
    ax.set_title("Scheldt discharge (waterinfo.be); shaded: storm windows")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.18), ncols=2)
    ax.margins(x=0)
    fig.savefig(out / "discharge.png")
    plt.close(fig)
    return {
        "title": "Scheldt discharge",
        "caption": "Daily mean discharge at Melle (tidal limit, measured) and Schelle (computed, "
        "incl. tributaries; the one used as the model's river source) from master /discharge, "
        "2018-2023, with the three storm windows shaded. Melle is tidally influenced: its daily "
        "means dip slightly below zero at times.",
    }


def make_all(out=FIG) -> list[dict]:
    style()
    out.mkdir(parents=True, exist_ok=True)
    windows = storm_windows()
    items = [
        ("bathymetry_sources.png", bathymetry_sources(out)),
        ("nllat.png", nllat(out)),
        ("boundary_tide.png", boundary_tide(out)),
    ]
    if windows:
        items.append(("gtsm_surge.png", gtsm_surge_fig(out, windows)))
        for event, (t0, t1) in windows.items():
            items.append((f"era5_{event}.png", era5_fig(out, event, t0, t1)))
    items.append(("discharge.png", discharge_fig(out, windows)))
    meta = [{"file": f, **m} for f, m in items]
    (out / "inputs.json").write_text(json.dumps(meta, indent=1) + "\n")
    (out / "captions.md").write_text(
        "# Figure captions: input data\n\nSources: master dataset v"
        f"{open_master().attrs['version']} and data/raw/*/SOURCE.md.\n\n"
        + "".join(f"- **{m['file']}** ({m['title']}): {m['caption']}\n" for m in meta)
    )
    return meta


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(f"wrote {len(make_all())} figures to {FIG}")


if __name__ == "__main__":
    main()
