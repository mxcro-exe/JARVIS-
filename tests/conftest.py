import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jarvis.core.app import build_app
from jarvis.core.permissions import AutoApproveConfirmer, AutoDenyConfirmer


@pytest.fixture()
def app(tmp_path):
    instance = build_app(data_dir=str(tmp_path / "data"), mock=True, confirmer=AutoApproveConfirmer(), with_plugins=False)
    yield instance
    instance.close()


@pytest.fixture()
def strict_app(tmp_path):
    instance = build_app(data_dir=str(tmp_path / "data"), mock=True, confirmer=AutoDenyConfirmer(), with_plugins=False)
    yield instance
    instance.close()
