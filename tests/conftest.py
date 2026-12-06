import pytest

from vm.sim import Simulator


@pytest.fixture
def sim(tmp_path):
    s = Simulator(state_dir=tmp_path)
    yield s
    s.close()
