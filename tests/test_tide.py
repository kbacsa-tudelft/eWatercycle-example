import numpy as np
import pandas as pd
import xarray as xr

from zeeland.model.tide import components, tide_only_levels


def _boundary():
    return xr.Dataset(
        {
            "tide_amplitude": (("bnd_point", "constituent"), [[1.0, 0.0, 0.0], [0.5, 0.0, 0.0]]),
            "tide_phase": (("bnd_point", "constituent"), [[0.0, 0.0, 0.0], [90.0, 0.0, 0.0]]),
        },
        coords={"bnd_point": [0, 1], "constituent": ["M2", "LA2", "MTM"]},
    )


def test_components_rename_and_drop_unknown():
    c = components(np.array([1.0, 0.1, 0.2]), np.zeros(3), ["M2", "LA2", "MTM"])
    assert list(c.index) == ["M2", "LABDA2"]  # MTM is not a hatyan constituent


def test_tide_only_levels_amplitude_and_mean():
    wl = tide_only_levels(_boundary(), xr.DataArray([0.1, -0.2]), "2019-03-01", "2019-03-16")
    assert wl.sizes == {"time": 15 * 144, "bnd_point": 2}
    assert pd.Timestamp(wl["time"].values[-1]) == pd.Timestamp("2019-03-15T23:50")
    mean = wl.mean("time").values
    assert np.allclose(mean, [0.1, -0.2], atol=0.01)
    half_range = (wl.max("time") - wl.min("time")).values / 2
    # M2 amplitude times its nodal factor (about 0.96-1.04)
    assert np.allclose(half_range, [1.0, 0.5], rtol=0.05)


def test_boundary_constituents_uses_master_for_its_own_model():
    import xarray as xr

    from zeeland.model.tide import boundary_constituents

    b = xr.Dataset(
        {
            "tide_amplitude": (
                ("bnd_point", "constituent"),
                [[1.0]],
                {"long_name": "FES2014 tidal elevation amplitude"},
            ),
            "tide_phase": (("bnd_point", "constituent"), [[30.0]]),
        },
        coords={"constituent": ["M2"], "bnd_point": [0], "lon": ("bnd_point", [3.0]),
                "lat": ("bnd_point", [51.5])},
    )  # fmt: skip
    out = boundary_constituents("fes2014", b)
    assert out["tide_amplitude"].item() == 1.0 and out["tide_phase"].item() == 30.0
