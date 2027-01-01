import os
import pathlib
import subprocess
import sys
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def run_cli(tmp_path, *args):
    if tmp_path is None:
        tmp_path = pathlib.Path(tempfile.mkdtemp(prefix="jarvis-test-"))
    env = dict(os.environ)
    env["JARVIS_DATA_DIR"] = str(tmp_path / "jarvis-data")
    return subprocess.run(
        [sys.executable, "jarvis_cli.py", *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
    )


def test_cli_help():
    proc = run_cli(None, "--help")
    assert proc.returncode == 0
    assert "--mock" in proc.stdout


def test_cli_once_mock(tmp_path):
    proc = run_cli(tmp_path, "--mock", "--once", "set volume 40")
    assert proc.returncode == 0, proc.stderr
    assert "set_volume" in proc.stdout
    assert "level" in proc.stdout


def test_cli_once_mock_chat(tmp_path):
    proc = run_cli(tmp_path, "--mock", "--once", "tell me a joke boss")
    assert proc.returncode == 0, proc.stderr
    assert "joke" in proc.stdout.lower()


def test_cli_lists_tools(tmp_path):
    proc = run_cli(tmp_path, "--mock", "--tools")
    assert proc.returncode == 0
    assert "open_app" in proc.stdout
    assert "delete_path" in proc.stdout
    assert "[dangerous]" in proc.stdout


def test_cli_repl_slash_commands(tmp_path):
    env = dict(os.environ)
    env["JARVIS_DATA_DIR"] = str(tmp_path / "jarvis-repl")
    proc = subprocess.run(
        [sys.executable, "jarvis_cli.py", "--mock"],
        cwd=PROJECT_ROOT,
        input="/help\n/status\n/memory add I prefer cyan\n/memory\n/log\n/exit\n",
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert proc.returncode == 0, proc.stderr
    assert "Remembered #" in proc.stdout
    assert "I prefer cyan" in proc.stdout
