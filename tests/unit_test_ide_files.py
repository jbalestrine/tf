import pytest
import ast
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from flask import Flask, jsonify, request

from utils.ide_files import execution_evidence, resolve_project_file


def test_resolves_project_paths_and_windows_separators(tmp_path):
    root = tmp_path.resolve()

    assert resolve_project_file(root, 'main.py') == root / 'main.py'
    assert resolve_project_file(root, r'src\feature.py') == root / 'src' / 'feature.py'


@pytest.mark.parametrize('relative_path', ['../outside.py', r'..\outside.py', 'C:/outside.py', '/outside.py'])
def test_rejects_paths_outside_project(tmp_path, relative_path):
    with pytest.raises(ValueError):
        resolve_project_file(tmp_path, relative_path)


def test_rejects_symlink_escape(tmp_path):
    root = tmp_path / 'project'
    outside = tmp_path / 'outside'
    root.mkdir()
    outside.mkdir()
    try:
        (root / 'linked').symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f'symlink creation is unavailable: {exc}')

    with pytest.raises(ValueError):
        resolve_project_file(root, 'linked/secret.py')


def test_execution_evidence_identifies_failed_assertions_and_changed_source(tmp_path):
    source = "assert 1 == 2, 'acceptance check failed'\n"
    candidate = tmp_path / "candidate.py"
    candidate.write_text(source, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(candidate)], capture_output=True, text=True, check=False, timeout=10,
    )
    evidence = execution_evidence("candidate.py", source, source, result)
    assert evidence["returncode"] != 0
    assert "acceptance check failed" in evidence["stderr"]
    assert evidence["source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
    assert evidence["source_unchanged"] is True
    assert "Process result only" in evidence["verification"]
    assert execution_evidence("candidate.py", source, "changed\n", result)["source_unchanged"] is False
    assert execution_evidence("empty.py", "", None, result)["source_unchanged"] is False


@pytest.mark.parametrize("filename", [None, "candidate.py"])
def test_ide_execute_returns_real_assertion_evidence_without_loading_live_app(tmp_path, filename):
    # Extract this existing route only: importing main would initialize live app state.
    tree = ast.parse((Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8"))
    route = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "api_ide_execute")
    route.decorator_list = []
    module = ast.fix_missing_locations(ast.Module(body=[route], type_ignores=[]))
    app = Flask(__name__)
    app.config["SCRIPTS_FOLDER"] = tmp_path
    namespace = {
        "app": app, "request": request, "jsonify": jsonify, "Path": Path,
        "__file__": str(tmp_path / "main.py"), "subprocess": subprocess,
        "tempfile": tempfile, "os": os, "sys": sys,
        "resolve_project_file": resolve_project_file,
        "_interpreter_cmd_for_path": lambda path, requested_shell: [sys.executable, str(path)],
    }
    exec(compile(module, "isolated_ide_route", "exec"), namespace)
    app.add_url_rule("/execute", view_func=namespace["api_ide_execute"], methods=["POST"])
    source = "assert 2 + 2 == 4\nprint('one acceptance assertion passed')\n"
    result = app.test_client().post("/execute", json={"filename": filename, "content": source, "shell": "python"})
    assert result.status_code == 200
    payload = result.get_json()
    assert payload["returncode"] == 0
    assert payload["evidence"]["source_sha256"] == hashlib.sha256(source.encode()).hexdigest()
    assert payload["evidence"]["source_unchanged"] is True
    assert "one acceptance assertion passed" in payload["evidence"]["stdout"]
    assert not list(tmp_path.glob("masterchief_exec_*"))
