"""eWaterCycle plugin for SFINCS (temporary placeholder for D-Flow FM, see decision log).

The parameter set is a SFINCS case directory written by `zeeland.model.sfincs` (sfincs.inp plus
input files). `setup()` copies the case into the config directory and can move tstart/tstop;
the model then runs in eWaterCycle's grpc4bmi SFINCS image.

    ps = ParameterSet(name="zeeland", directory=case, config="sfincs.inp", target_model="sfincs")
    model = Sfincs(parameter_set=ps)
    cfg_file, cfg_dir = model.setup(end_time="2019-03-02T00:00:00Z")
    model.initialize(cfg_file)
"""

import shutil
from contextlib import suppress
from pathlib import Path

import numpy as np
import pandas as pd
from docker.errors import NotFound
from ewatercycle.base.model import ContainerizedModel
from ewatercycle.container import ContainerImage, start_container

BMI_IMAGE = "ghcr.io/ewatercycle/sfincs-bmiserver:sfincs-v2.0.2-blockhaus-release-q2-2023"
BMI_PORT = 50051  # port of the grpc4bmi server in this image
TIME_FMT = "%Y%m%d %H%M%S"


def read_inp(path: Path) -> dict[str, str]:
    lines = (line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
    return {k.strip(): v.strip() for k, v in lines}


def write_inp(path: Path, inp: dict[str, str]) -> None:
    path.write_text("".join(f"{k:<16}= {v}\n" for k, v in inp.items()))


def _container(bmi):
    """The docker container behind eWaterCycle's wrapped grpc4bmi client."""
    while not hasattr(bmi, "container"):
        bmi = bmi.origin
    return bmi.container


class Sfincs(ContainerizedModel):
    bmi_image: ContainerImage = ContainerImage(BMI_IMAGE)
    # CPUs the container may use, e.g. "0-3" (docker cpuset). None = all. The image cannot take
    # OMP_NUM_THREADS, so parallel runs are kept apart by pinning (scripts/run_campaign.py).
    cpuset: str | None = None

    def _make_cfg_file(self, start_time: str | None = None, end_time: str | None = None):
        """Copy sfincs.inp and the input files it names into the config dir; optionally set
        tstart/tstop (ISO 8601, UTC)."""
        if self.parameter_set is None:
            raise ValueError("Sfincs needs a parameter_set (a SFINCS case directory)")
        src = Path(self.parameter_set.directory)
        inp = read_inp(src / self.parameter_set.config.name)
        for key, name in inp.items():
            if key.endswith("file"):
                shutil.copy2(src / name, self._cfg_dir / name)
        cfg_file = self._cfg_dir / self.parameter_set.config.name
        tref = pd.to_datetime(inp["tref"], format=TIME_FMT)
        for key, value in (("tstart", start_time), ("tstop", end_time)):
            if value is not None:
                t = pd.Timestamp(value)
                t = t.tz_convert("UTC").tz_localize(None) if t.tz else t
                if t < tref:
                    raise ValueError(f"{key} {value} is before tref {tref}")
                inp[key] = t.strftime(TIME_FMT)
        write_inp(cfg_file, inp)
        return cfg_file

    def _make_bmi_instance(self):
        # The case is copied into the config dir, so no other directories are mounted.
        bmi = start_container(
            image=self.bmi_image, work_dir=self._cfg_dir, image_port=BMI_PORT, timeout=300
        )
        if self.cpuset is not None:
            _container(bmi).update(cpuset_cpus=self.cpuset)
        return bmi

    def finalize(self) -> None:
        """Finalize, then remove the stopped container (grpc4bmi only stops it)."""
        container = _container(self._bmi)
        super().finalize()
        with suppress(NotFound):
            container.remove(force=True)

    def cell_indices(self, x: np.ndarray, y: np.ndarray) -> np.ndarray:
        """Index into `zs` of the active cell nearest to each (x, y) in model coordinates."""
        xz, yz = self.get_value("z_xz"), self.get_value("z_yz")
        dx = xz[None, :] - np.asarray(x)[:, None]
        dy = yz[None, :] - np.asarray(y)[:, None]
        d2 = dx**2 + dy**2
        return d2.argmin(axis=1)
