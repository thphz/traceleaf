import io
import sys

import pytest
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import run_dashboard as launcher


def test_launcher_rejects_non_loopback_before_starting_services(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['run_dashboard.py', '--host', '0.0.0.0'])
    probe = Mock()
    monkeypatch.setattr(launcher, 'probe', probe)
    with pytest.raises(SystemExit) as exc:
        launcher.main()
    assert exc.value.code == 2
    probe.assert_not_called()


def test_silent_server_does_not_block_startup_timeout(monkeypatch, tmp_path):
    release = threading.Event()

    class SilentOutput:
        def __iter__(self):
            release.wait(2)
            return iter(())

    proc = Mock(stdout=SilentOutput(), returncode=None)
    proc.poll.return_value = None
    monkeypatch.setattr(launcher, '__file__', str(tmp_path / 'run_dashboard.py'))
    monkeypatch.setattr(launcher.subprocess, 'Popen', lambda *args, **kwargs: proc)
    stopped = []
    monkeypatch.setattr(launcher, '_stop', stopped.append)
    try:
        result, password = launcher.start_own_serve('http://127.0.0.1:4096', 4096, timeout_s=0.05)
        assert result is proc and password is None
        assert stopped == [proc]
    finally:
        release.set()


def test_server_password_must_be_confirmed_before_return(monkeypatch, tmp_path):
    password = 'a' * 24
    proc = Mock(stdout=io.StringIO('server password ' + password + '\n'), returncode=None)
    proc.poll.return_value = None
    monkeypatch.setattr(launcher, '__file__', str(tmp_path / 'run_dashboard.py'))
    monkeypatch.setattr(launcher.subprocess, 'Popen', lambda *args, **kwargs: proc)
    monkeypatch.setattr(launcher, 'probe', lambda base, pw, timeout: pw == password)
    result, found = launcher.start_own_serve('http://127.0.0.1:4096', 4096, timeout_s=1)
    assert result is proc and found == password


def test_windows_stops_only_owned_process_tree(monkeypatch):
    proc = Mock(pid=12345)
    proc.poll.return_value = None
    monkeypatch.setattr(launcher, 'os', SimpleNamespace(name='nt'))
    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr(launcher.subprocess, 'run', run)
    launcher._stop(proc)
    assert run.call_args.args[0] == ['taskkill', '/PID', '12345', '/T', '/F']
    proc.wait.assert_called_once_with(timeout=5)
    proc.terminate.assert_not_called()


def test_already_exited_process_is_not_targeted(monkeypatch):
    proc = Mock(pid=12345)
    proc.poll.return_value = 0
    run = Mock()
    monkeypatch.setattr(launcher.subprocess, 'run', run)
    launcher._stop(proc)
    run.assert_not_called()
    proc.terminate.assert_not_called()
