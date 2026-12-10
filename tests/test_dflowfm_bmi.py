"""Tests for the D-Flow FM BMI adapter against a fake libdflowfm (no container needed)."""

import ctypes

import numpy as np
import pytest

from zeeland.bmi import dflowfm_bmi
from zeeland.bmi.dflowfm_bmi import DflowfmBmi, _runs


class FakeLib:
    """Mimics the ctypes calls of libdflowfm.so on numpy arrays."""

    def __init__(self):
        self.vars = {
            "s1": np.array([0.1, 0.2, 0.3, 0.4]),
            "bl": np.array([-5.0, -6.0, -7.0, -8.0]),
            "xz": np.array([0.0, 1.0, 2.0, 3.0]),
            "yz": np.array([10.0, 11.0, 12.0, 13.0]),
            "zbndz": np.zeros(5),
        }
        self.t, self.config, self.compound = 0.0, None, {}

    def initialize(self, buf):
        self.config = buf.value.decode()
        return 0

    def update(self, dt):
        self.t += dt.value
        return 0

    def finalize(self):
        self.finalized = True
        return 0

    def _time(self, ref, value):
        ref._obj.value = value

    def get_start_time(self, ref):
        self._time(ref, 0.0)

    def get_end_time(self, ref):
        self._time(ref, 3600.0)

    def get_current_time(self, ref):
        self._time(ref, self.t)

    def get_time_step(self, ref):
        self._time(ref, 600.0)

    def get_version_string(self, buf):
        buf.value = b"Deltares, D-Flow FM 2027.01 (fake)"

    def get_var_type(self, name, buf):
        buf.value = b"double"

    def get_var_rank(self, name, ref):
        ref._obj.value = self.vars[name.decode()].ndim

    def get_var_shape(self, name, shape):
        for i, n in enumerate(self.vars[name.decode()].shape):
            shape[i] = n

    def get_var(self, name, ref):
        v = self.vars.get(name.decode())
        ref._obj.value = None if v is None else v.ctypes.data  # D-Flow: null for unknown names

    def _read(self, ptr, n):
        return np.ctypeslib.as_array(ctypes.cast(ptr, ctypes.POINTER(ctypes.c_double)), (n,))

    def set_var(self, name, ptr):
        arr = self.vars[name.decode()]
        arr[:] = self._read(ptr, arr.size)

    def set_var_slice(self, name, start, count, ptr):
        arr = self.vars[name.decode()]
        arr[start[0] : start[0] + count[0]] = self._read(ptr, count[0])

    def set_compound_field(self, var, item, field, ptr):
        self.compound[(var, item, field)] = float(self._read(ptr, 1)[0])


@pytest.fixture
def model(tmp_path, monkeypatch):
    fake = FakeLib()
    monkeypatch.setattr(dflowfm_bmi, "_load_library", lambda path=None: fake)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "case").mkdir()
    mdu = tmp_path / "case" / "box.mdu"
    mdu.write_text("")
    m = DflowfmBmi()
    m.initialize(str(mdu))
    return m, fake


def test_initialize_runs_in_mdu_folder(model, tmp_path):
    m, fake = model
    assert fake.config == "box.mdu"
    assert dflowfm_bmi.os.getcwd() == str(tmp_path / "case")
    assert m.get_component_name() == "Deltares, D-Flow FM 2027.01 (fake)"


def test_time_and_update_until(model):
    m, fake = model
    assert (m.get_start_time(), m.get_end_time(), m.get_time_step()) == (0.0, 3600.0, 600.0)
    m.update()
    assert m.get_current_time() == 600.0
    m.update_until(1500.0)  # the library's own update_until is a no-op
    assert m.get_current_time() == 1500.0
    m.update_until(1000.0)  # already past: nothing happens
    assert m.get_current_time() == 1500.0


def test_get_value_copies(model):
    m, fake = model
    dest = np.empty(4)
    m.get_value("s1", dest)
    np.testing.assert_array_equal(dest, [0.1, 0.2, 0.3, 0.4])
    fake.vars["s1"][0] = 9.0
    assert dest[0] == 0.1
    out = m.get_value_at_indices("bl", np.empty(2), np.array([3, 1]))
    np.testing.assert_array_equal(out, [-8.0, -6.0])
    assert m.get_var_type("s1") == "float64"
    assert m.get_var_nbytes("zbndz") == 40
    assert not m.get_value_ptr("s1").flags.writeable


def test_set_value_and_slices(model):
    m, fake = model
    m.set_value("zbndz", np.arange(5.0))
    np.testing.assert_array_equal(fake.vars["zbndz"], [0, 1, 2, 3, 4])
    m.set_value_at_indices("zbndz", np.array([0, 1, 3]), np.array([10.0, 11.0, 13.0]))
    np.testing.assert_array_equal(fake.vars["zbndz"], [10, 11, 2, 13, 4])


def test_compound_field(model):
    m, fake = model
    m.set_value("gates/G1/door_height", np.array([2.5]))  # not exposed by get_var: setter
    assert fake.compound == {(b"gates", b"G1", b"door_height"): 2.5}
    # exposed by get_var (structure in the network): written through the pointer, because
    # D-Flow's set_compound_field does not store it; get_var takes the lower-case field name
    fake.vars["generalstructures/osk/gateloweredgelevel"] = np.array([1.0])
    m.set_value("generalstructures/osk/GateLowerEdgeLevel", np.array([-7.17]))
    assert fake.vars["generalstructures/osk/gateloweredgelevel"][0] == -7.17
    assert len(fake.compound) == 1


def test_grids(model):
    m, _ = model
    assert m.get_var_grid("s1") == 0 and m.get_var_grid("zbndz") == 1
    assert m.get_grid_type(0) == "points" and m.get_grid_size(0) == 4
    np.testing.assert_array_equal(m.get_grid_x(0, np.empty(4)), [0, 1, 2, 3])
    np.testing.assert_array_equal(m.get_grid_y(0, np.empty(4)), [10, 11, 12, 13])
    with pytest.raises(NotImplementedError):
        m.get_grid_x(1, np.empty(5))


def test_runs():
    assert _runs(np.array([0, 1, 2, 5, 6, 9])) == [(0, 0, 3), (3, 5, 2), (5, 9, 1)]
    assert _runs(np.array([4])) == [(0, 4, 1)]
