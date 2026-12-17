"""Local launch refuses altered model bytes and insecure/occupied startup state."""
import json
import os
import socket
import sys
from unittest.mock import Mock

import pytest

from scripts import run_local_workspace
from scripts.run_local_workspace import ensure_ports_free, private_token, validate_assets


@pytest.mark.skipif(os.name == 'nt', reason='The Windows launcher uses an in-memory token')
def test_private_token_is_owner_only_and_never_silently_rotated(tmp_path):
    path = tmp_path / 'local.json'
    original = private_token(path)
    assert len(original) >= 32 and path.stat().st_mode & 0o077 == 0
    assert private_token(path) == original
    path.chmod(0o644)
    with pytest.raises(ValueError, match='owner-only'):
        private_token(path)
    path.chmod(0o600)
    path.write_text(json.dumps({'api_token':'short'}))
    with pytest.raises(ValueError, match='invalid'):
        private_token(path)


def test_occupied_loopback_port_is_not_taken_over():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        listener.listen()
        with pytest.raises(ValueError, match='occupied'):
            ensure_ports_free([listener.getsockname()[1]])


def test_altered_gguf_refuses_before_any_process_is_started(tmp_path):
    binary = tmp_path / 'existing-binary'
    binary.write_text('unused')
    binary.chmod(0o700)
    audit = tmp_path / 'audit.json'
    audit.write_text('{}')
    gguf = tmp_path / 'model.gguf'
    gguf.write_bytes(b'changed bytes')
    with pytest.raises(ValueError, match='pinned'):
        validate_assets(binary,binary,tmp_path,gguf,audit,tmp_path)


@pytest.mark.parametrize(('runtime_status', 'exit_code'), [('ready', 0), ('index_not_ready', 2), ('service_error', 2)])
def test_status_reports_connected_engine_only(monkeypatch, runtime_status, exit_code):
    response = Mock()
    response.json.return_value = {'runtime': {'status': runtime_status}}
    monkeypatch.setattr(run_local_workspace.requests, 'get', Mock(return_value=response))
    monkeypatch.setattr(sys, 'argv', ['run_local_workspace.py', '--status'])

    if exit_code:
        with pytest.raises(SystemExit) as error:
            run_local_workspace.main()
        assert error.value.code == exit_code
    else:
        run_local_workspace.main()


def test_wait_ready_retries_until_financial_engine_connects(monkeypatch):
    disconnected = Mock(ok=True)
    disconnected.json.return_value = {'runtime': {'status': 'index_not_ready'}}
    connected = Mock(ok=True)
    connected.json.return_value = {'runtime': {'status': 'ready'}}
    get = Mock(side_effect=[disconnected, connected])
    monkeypatch.setattr(run_local_workspace.requests, 'get', get)
    monkeypatch.setattr(run_local_workspace.time, 'sleep', Mock())
    process = Mock()
    process.poll.return_value = None

    run_local_workspace.wait_ready(process, 'http://127.0.0.1:4180/api/health',
                                   check=run_local_workspace.workspace_ready)

    assert get.call_count == 2
