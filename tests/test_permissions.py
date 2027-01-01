import os

import pytest

from jarvis.core.permissions import (
    CliConfirmer,
    ConfirmationRequest,
    Decision,
    PermissionManager,
    RISK_DANGEROUS,
    RISK_MEDIUM,
    RISK_SAFE,
    describe_action,
)


class RecordingConfirmer:
    def __init__(self, allowed=True, remember_session=False, persist=False):
        self.allowed = allowed
        self.remember_session = remember_session
        self.persist = persist
        self.requests = []

    def confirm(self, request):
        self.requests.append(request)
        from jarvis.core.permissions import ConfirmationResult

        return ConfirmationResult(allowed=self.allowed, remember_session=self.remember_session, persist=self.persist)


@pytest.fixture()
def manager(app):
    return app.permissions


def test_safe_tier_never_asks(manager):
    decision = manager.authorize("open_app", RISK_SAFE, {"name": "chrome"})
    assert decision.allowed and decision.approval == "auto-safe"


def test_medium_tier_asks_once(manager):
    confirmer = RecordingConfirmer(allowed=False)
    manager.confirmer = confirmer
    decision = manager.authorize("move_path", RISK_MEDIUM, {"src": "a", "dst": "b"})
    assert not decision.allowed and decision.approval == "user-rejected"
    assert len(confirmer.requests) == 1


def test_medium_tier_session_allow(manager):
    confirmer = RecordingConfirmer(allowed=True, remember_session=True)
    manager.confirmer = confirmer
    manager.authorize("move_path", RISK_MEDIUM, {"src": "a", "dst": "b"})
    manager.authorize("move_path", RISK_MEDIUM, {"src": "c", "dst": "d"})
    assert len(confirmer.requests) == 1
    assert "move_path" in manager.session_allowed()


def test_dangerous_tier_always_asks(manager):
    confirmer = RecordingConfirmer(allowed=True, remember_session=True)
    manager.confirmer = confirmer
    first = manager.authorize("run_command", RISK_DANGEROUS, {"command": "dir"})
    second = manager.authorize("run_command", RISK_DANGEROUS, {"command": "dir"})
    assert first.allowed and second.allowed
    assert len(confirmer.requests) == 2


def test_deny_list_blocks_tool(manager):
    manager.config.set("permissions.deny", ["run_command"])
    decision = manager.authorize("run_command", RISK_MEDIUM, {"command": "dir"})
    assert not decision.allowed and decision.approval == "denied"


def test_persist_adds_to_config_allow(manager, tmp_path):
    config_file = os.path.join(str(tmp_path), "saved.yaml")
    manager.config.config_path = config_file
    confirmer = RecordingConfirmer(allowed=True, persist=True)
    manager.confirmer = confirmer
    decision = manager.authorize("move_path", RISK_MEDIUM, {"src": "a", "dst": "b"})
    assert decision.allowed and decision.approval == "saved-allow"
    assert "move_path" in manager.config.get("permissions.allow")
    assert os.path.isfile(config_file)


def test_describe_action():
    assert describe_action("set_volume", {"level": 40}) == "Change system volume"
    assert "C:\\temp\\x.txt" in describe_action("read_file", {"path": "C:\\temp\\x.txt"})
