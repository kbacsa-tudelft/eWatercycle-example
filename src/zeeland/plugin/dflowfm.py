"""eWaterCycle plugin for D-Flow FM (spec Phase 4, Stage C).

The parameter set is a D-Flow FM case directory written by `zeeland.model.dflowfm` (zeeland.mdu
plus its input files). `setup()` copies the case files (not earlier output) into the config
directory and can move the start and end time (`TStart`/`TStop`, seconds since `RefDate`). The
model runs in our D-Flow FM grpc4bmi image, pinned by digest (environment/dflowfm.image).
eWaterCycle cannot parse a digest reference, so the plugin uses a local tag made from the digest
(`localhost/dflowfm-grpc4bmi:sha-<12 hex>`), created from the pinned image when missing.

    ps = ParameterSet(name="zeeland", directory=case, config="zeeland.mdu",
                      target_model="dflowfm")
    model = DflowFM(parameter_set=ps, cpuset="0-3")
    cfg_file, cfg_dir = model.setup(end_time="2019-03-09T00:00:00Z")
    model.initialize(cfg_file)

Variables beyond the adapter's grid variables (`xz`, `yz`, `ndxi`, structure fields such as
`generalstructures/osk_roompot/GateLowerEdgeLevel`) are read and set with `get_raw` / `set_raw`,
which go straight to the BMI client.
"""

import re
import shutil
from contextlib import suppress
from pathlib import Path

import numpy as np
import pandas as pd
from docker.errors import NotFound
from ewatercycle.base.model import ContainerizedModel
from ewatercycle.container import ContainerImage, start_container

IMAGE_FILE = Path(__file__).resolve().parents[3] / "environment" / "dflowfm.image"
# <registry>/<name>@sha256:<digest>, or sha256:<image id> for a local build not yet pushed
PINNED_IMAGE = IMAGE_FILE.read_text().strip()
BMI_IMAGE = f"localhost/dflowfm-grpc4bmi:sha-{PINNED_IMAGE.split('sha256:')[1][:12]}"
BMI_PORT = 50051  # port of the grpc4bmi server in the image
KEY = re.compile(r"^(\s*)(\w+)(\s*=\s*)([^#\n]*?)(\s*#.*)?$")


def read_mdu_value(text: str, key: str) -> str:
    for line in text.splitlines():
        m = KEY.match(line)
        if m and m.group(2).lower() == key.lower():
            return m.group(4).strip()
    raise KeyError(f"{key} not in the .mdu")


def set_mdu_value(text: str, key: str, value: str) -> str:
    """Replace the value of `key` (case-insensitive), keeping the layout and comment."""
    out, done = [], False
    for line in text.splitlines(keepends=True):
        m = KEY.match(line.rstrip("\n"))
        if m and not done and m.group(2).lower() == key.lower():
            line = f"{m.group(1)}{m.group(2)}{m.group(3)}{value}{m.group(5) or ''}\n"
            done = True
        out.append(line)
    if not done:
        raise KeyError(f"{key} not in the .mdu")
    return "".join(out)


def ensure_local_tag(local: str = BMI_IMAGE, pinned: str = PINNED_IMAGE) -> str:
    """Tag the digest-pinned image as `local` (pulls it first if needed)."""
    import docker

    client = docker.from_env()
    try:
        client.images.get(local)
    except docker.errors.ImageNotFound:
        try:
            image = client.images.get(pinned)
        except docker.errors.ImageNotFound:
            image = client.images.pull(pinned)
        repo, tag = local.rsplit(":", 1)
        image.tag(repo, tag)
    return local


def _container(bmi):
    """The docker container behind eWaterCycle's wrapped grpc4bmi client."""
    while not hasattr(bmi, "container"):
        bmi = bmi.origin
    return bmi.container


def _client(bmi):
    """The grpc4bmi client behind eWaterCycle's wrappers (for variables without a grid)."""
    while hasattr(bmi, "origin"):
        bmi = bmi.origin
    return bmi


class DflowFM(ContainerizedModel):
    bmi_image: ContainerImage = ContainerImage(BMI_IMAGE)
    # CPUs the container may use, e.g. "0-3" (docker cpuset). None = all. The image runs 4
    # OpenMP threads; parallel runs are kept apart by pinning (scripts/run_campaign.py).
    cpuset: str | None = None

    def _make_cfg_file(self, start_time: str | None = None, end_time: str | None = None):
        """Copy the case files into the config dir; optionally set TStart/TStop (ISO 8601)."""
        if self.parameter_set is None:
            raise ValueError("DflowFM needs a parameter_set (a D-Flow FM case directory)")
        src = Path(self.parameter_set.directory)
        for f in src.iterdir():
            if f.is_file() and f.suffix != ".cache":
                shutil.copy2(f, self._cfg_dir / f.name)
        cfg_file = self._cfg_dir / self.parameter_set.config.name
        text = cfg_file.read_text()
        if read_mdu_value(text, "tUnit").upper() != "S":
            raise ValueError("the .mdu must use tUnit = S")
        ref = pd.to_datetime(read_mdu_value(text, "refDate"), format="%Y%m%d")
        for key, value in (("tStart", start_time), ("tStop", end_time)):
            if value is not None:
                t = pd.Timestamp(value)
                t = t.tz_convert("UTC").tz_localize(None) if t.tz else t
                if t < ref:
                    raise ValueError(f"{key} {value} is before RefDate {ref:%Y-%m-%d}")
                text = set_mdu_value(text, key, f"{(t - ref).total_seconds():.1f}")
        cfg_file.write_text(text)
        return cfg_file

    def _make_bmi_instance(self):
        # The case is copied into the config dir, so no other directories are mounted.
        ensure_local_tag(self.bmi_image)
        bmi = start_container(
            image=self.bmi_image, work_dir=self._cfg_dir, image_port=BMI_PORT, timeout=300
        )
        if self.cpuset is not None:
            _container(bmi).update(cpuset_cpus=self.cpuset)
        return bmi

    def finalize(self) -> None:
        """Finalize, then remove the stopped container (grpc4bmi only stops it)."""
        holder = self._bmi
        while not hasattr(holder, "container"):
            holder = holder.origin
        container = holder.container
        super().finalize()
        with suppress(NotFound):
            container.remove(force=True)
        del holder.container  # so grpc4bmi's __del__ does not stop the removed container

    def get_raw(self, name: str) -> np.ndarray:
        bmi = _client(self._bmi)
        n = bmi.get_var_nbytes(name) // bmi.get_var_itemsize(name)
        return bmi.get_value(name, np.empty(n, dtype=bmi.get_var_type(name)))

    def set_raw(self, name: str, values) -> None:
        _client(self._bmi).set_value(name, np.atleast_1d(np.asarray(values, dtype=float)))

    def cell_indices(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Index into `s1` of the flow cell (not a boundary cell) nearest to each (x, y)."""
        ndxi = int(self.get_raw("ndxi")[0])
        xz, yz = self.get_raw("xz")[:ndxi], self.get_raw("yz")[:ndxi]
        d2 = (xz[None, :] - np.asarray(x)[:, None]) ** 2 + (
            yz[None, :] - np.asarray(y)[:, None]
        ) ** 2
        return d2.argmin(axis=1)

    def boundary_slice(self) -> slice:
        """Flow nodes of the water level boundary cells, in `zbndz` order (Stage B)."""
        return slice(int(self.get_raw("ndxi")[0]), int(self.get_raw("ndx")[0]))
