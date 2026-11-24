"""Admin-only deployment bundle planning and staging."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import fnmatch
import os
from pathlib import Path
import sqlite3
import threading
import uuid
import zipfile
from urllib.parse import urlencode

from flask import Blueprint, current_app, jsonify, request, send_file, session
from flask_login import current_user

from managers.project_workspace import ProjectWorkspaceStore


deploy_bp = Blueprint("deployments", __name__)
_PLAN_LOCK = threading.Lock()
_DEPLOY_PLANS: dict[str, dict[str, object]] = {}
_PLAN_TTL = timedelta(minutes=10)
_SUPPORTED_TARGETS = {
    "local": "Local Windows/Linux",
    "wsl": "WSL",
    "wsl2": "WSL2",
    "usb": "USB drive",
    "wpf": "WPF desktop application",
    "exe": "Standalone Windows executable (EXE)",
    "pypi": "PyPI release package (wheel & sdist)",
}
_FUTURE_TARGETS = (
    "Remote server (SSH)",
    "Hyper-V",
    "Docker",
    "AKS",
    "Render",
)
_EXCLUDED_DIRECTORIES = {
    ".git", ".venv", "venv", "venv310", "__pycache__", "node_modules",
    "build", "dist", "data", "logs", "backup", "backups", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".tox", "htmlcov",
}
_EXCLUDED_FILE_PATTERNS = (
    ".env",
    ".env.*",
    "*.log",
    "*.db",
    "*.sqlite",
    "*.sqlite3",
    "*.tfstate",
    "*.tfstate.*",
    "*.pyc",
    "*.gguf",
    "*.pem",
    "*.key",
    "*.p12",
    "*.pfx",
    "*.pypirc",
    ".pyirc*",
    "*backup*",
    "*credentials*.json",
    "service-account*.json",
)


def _is_admin() -> bool:
    try:
        return bool(
            current_user.is_authenticated
            and getattr(current_user, "provider", None) == "rbac"
            and str(getattr(current_user, "role", "") or "").casefold() == "admin"
            and "*" in (getattr(current_user, "permissions", None) or [])
        )
    except (AttributeError, RuntimeError):
        return False


def _admin_required():
    if not _is_admin():
        return jsonify({"ok": False, "error": "An authenticated RBAC admin account is required."}), 403
    return None


def _project_workspace_store() -> ProjectWorkspaceStore:
    database_path = current_app.config.get("PROJECT_WORKSPACE_DB")
    if not database_path:
        database_path = Path(current_app.root_path) / "data" / "project_workspaces.sqlite3"
    return ProjectWorkspaceStore(database_path)


def _source_root() -> Path:
    root = Path(current_app.config.get("DEPLOY_SOURCE_ROOT", Path(__file__).resolve().parents[1]))
    return root.resolve()


def _safe_destination(raw_destination: object, source_root: Path) -> Path:
    if not isinstance(raw_destination, str) or not raw_destination.strip() or len(raw_destination) > 1000:
        raise ValueError("Choose an absolute destination directory.")
    destination = Path(raw_destination.strip()).expanduser()
    if not destination.is_absolute():
        raise ValueError("Destination must be an absolute path.")
    destination = destination.resolve()
    try:
        destination.relative_to(source_root)
    except ValueError:
        pass
    else:
        raise ValueError("Choose a destination outside the MasterChief source directory.")

    existing_parent = destination
    while not existing_parent.exists() and existing_parent != existing_parent.parent:
        existing_parent = existing_parent.parent
    if not existing_parent.is_dir():
        raise ValueError("The destination or its nearest existing parent must be a directory.")
    if not os.access(existing_parent, os.W_OK):
        raise ValueError("The destination parent is not writable by the MasterChief process.")
    if destination.exists() and not destination.is_dir():
        raise ValueError("The destination path exists and is not a directory.")
    return destination


def _is_excluded(relative_path: Path) -> bool:
    if any(part.casefold() in _EXCLUDED_DIRECTORIES for part in relative_path.parts[:-1]):
        return True
    if tuple(part.casefold() for part in relative_path.parts[:2]) == ("config", "environments"):
        return True
    name = relative_path.name.casefold()
    return any(fnmatch.fnmatch(name, pattern.casefold()) for pattern in _EXCLUDED_FILE_PATTERNS)


def _collect_files(source_root: Path) -> list[tuple[Path, int, int]]:
    files = []
    for current, directories, filenames in os.walk(source_root, followlinks=False):
        current_path = Path(current)
        directories[:] = [
            name for name in directories
            if name.casefold() not in _EXCLUDED_DIRECTORIES
            and not (current_path / name).is_symlink()
            and not name.casefold().endswith(".egg-info")
        ]
        for filename in filenames:
            path = current_path / filename
            relative_path = path.relative_to(source_root)
            if _is_excluded(relative_path) or path.is_symlink():
                continue
            try:
                stat = path.stat(follow_symlinks=False)
            except OSError as exc:
                raise ValueError(f"Could not inspect source file {relative_path}: {exc}") from exc
            if not path.is_file():
                continue
            files.append((relative_path, stat.st_size, stat.st_mtime_ns))
    if not files:
        raise ValueError("No eligible application source files were found to bundle.")
    return files


def _purge_expired_plans() -> None:
    cutoff = datetime.now(timezone.utc) - _PLAN_TTL
    for plan_id, plan in list(_DEPLOY_PLANS.items()):
        if plan["created_at"] < cutoff:
            _DEPLOY_PLANS.pop(plan_id, None)


@deploy_bp.get("/deploy-center")
def deploy_center_page():
    denied = _admin_required()
    if denied:
        return denied
    return send_file(Path(__file__).resolve().parents[1] / "deploy_center.html")


@deploy_bp.get("/api/deployments/capabilities")
def deployment_capabilities():
    denied = _admin_required()
    if denied:
        return denied
    targets = [
        {
            "id": target_id,
            "name": name,
            "available": True,
            "operation": (
                "Create a confirmed WPF desktop application bundle"
                if target_id == "wpf"
                else (
                    "Create a confirmed standalone executable bundle"
                    if target_id == "exe"
                    else (
                        "Create a confirmed PyPI package build bundle"
                        if target_id == "pypi"
                        else "Create a confirmed source bundle"
                    )
                )
            ),
        }
        for target_id, name in _SUPPORTED_TARGETS.items()
    ]
    targets.extend(
        {"id": name.casefold().replace(" ", "-"), "name": name, "available": False, "operation": "Not executable yet"}
        for name in _FUTURE_TARGETS
    )
    return jsonify({"ok": True, "targets": targets})


@deploy_bp.post("/api/deployments/preview")
def deployment_preview():
    denied = _admin_required()
    if denied:
        return denied
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify({"ok": False, "error": "Provide a JSON deployment plan."}), 400
    target = body.get("target")
    if target not in _SUPPORTED_TARGETS:
        return jsonify({"ok": False, "error": "Choose an available deployment target."}), 400

    source_root = _source_root()
    if not source_root.is_dir():
        current_app.logger.error("Deployment source directory is missing: %s", source_root)
        return jsonify({"ok": False, "error": "MasterChief source directory is unavailable."}), 500
    try:
        destination = _safe_destination(body.get("destination"), source_root)
        files = _collect_files(source_root)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    plan_id = uuid.uuid4().hex
    plan = {
        "id": plan_id,
        "target": target,
        "destination": str(destination),
        "files": files,
        "created_at": datetime.now(timezone.utc),
    }
    with _PLAN_LOCK:
        _purge_expired_plans()
        _DEPLOY_PLANS[plan_id] = plan

    return jsonify({
        "ok": True,
        "plan": {
            "id": plan_id,
            "target": _SUPPORTED_TARGETS[target],
            "destination": str(destination),
            "file_count": len(files),
            "size_bytes": sum(size for _, size, _ in files),
            "expires_in_seconds": int(_PLAN_TTL.total_seconds()),
            "exclusions": ["runtime data", "secrets", "virtual environments", "builds and caches"],
        },
    })


@deploy_bp.post("/api/deployments/execute")
def deployment_execute():
    denied = _admin_required()
    if denied:
        return denied
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("confirmed") is not True:
        return jsonify({"ok": False, "error": "Explicit confirmation is required before staging a bundle."}), 400
    workspace_id = body.get("workspace_id")
    if workspace_id is not None:
        if not isinstance(workspace_id, str) or not workspace_id:
            return jsonify({"ok": False, "error": "A valid project workspace is required."}), 400
        workspace = _project_workspace_store().get_for_owner(
            str(session.get("_user_id") or "local"), workspace_id
        )
        if workspace is None:
            return jsonify({"ok": False, "error": "Project workspace not found."}), 404
    plan_id = body.get("plan_id")
    if not isinstance(plan_id, str):
        return jsonify({"ok": False, "error": "A valid deployment preview is required."}), 400
    with _PLAN_LOCK:
        _purge_expired_plans()
        plan = _DEPLOY_PLANS.get(plan_id)
    if not plan:
        return jsonify({"ok": False, "error": "Deployment preview expired or was not found. Create a new preview."}), 404

    source_root = _source_root()
    destination = Path(str(plan["destination"]))
    files = plan["files"]
    try:
        for relative_path, expected_size, expected_mtime in files:
            source_file = source_root / relative_path
            stat = source_file.stat(follow_symlinks=False)
            if source_file.is_symlink() or not source_file.is_file():
                raise ValueError(f"Source file changed after preview: {relative_path}")
            if stat.st_size != expected_size or stat.st_mtime_ns != expected_mtime:
                raise ValueError(f"Source file changed after preview: {relative_path}")

        destination.mkdir(parents=True, exist_ok=True)
        filename = f"MasterChief-{plan['target']}-{plan_id[:8]}.zip"
        bundle_path = destination / filename
        with zipfile.ZipFile(bundle_path, mode="x", compression=zipfile.ZIP_DEFLATED) as bundle:
            for relative_path, _, _ in files:
                source_file = source_root / relative_path
                if source_file.is_symlink():
                    raise ValueError(f"Source file changed after preview: {relative_path}")
                bundle.write(source_file, arcname=relative_path.as_posix())

            if plan["target"] == "wpf":
                _write_wpf_assets(bundle)
            elif plan["target"] == "exe":
                _write_exe_assets(bundle)
            elif plan["target"] == "pypi":
                _write_pypi_assets(bundle)
    except FileExistsError:
        return jsonify({"ok": False, "error": "A bundle with that name already exists; create a new preview."}), 409
    except (OSError, ValueError, zipfile.BadZipFile) as exc:
        if "bundle_path" in locals() and bundle_path.exists():
            bundle_path.unlink()
        current_app.logger.exception("Deployment bundle staging failed.")
        return jsonify({"ok": False, "error": f"Could not stage the deployment bundle: {exc}"}), 500

    with _PLAN_LOCK:
        _DEPLOY_PLANS.pop(plan_id, None)
    activity_warning = None
    if workspace_id:
        try:
            event = _project_workspace_store().record_event(
                str(session.get("_user_id") or "local"),
                workspace_id,
                "bundle_staged",
                f"Bundle staged for {_SUPPORTED_TARGETS[str(plan['target'])]}; not deployed.",
                "/deploy-center?" + urlencode({"workspace_id": workspace_id}),
                {
                    "target": str(plan["target"]),
                    "file_count": len(files),
                    "bundle_name": bundle_path.name,
                },
                event_key=f"bundle:{plan_id}",
            )
            if event is None:
                raise ValueError("Project workspace not found while recording staged bundle.")
        except (OSError, sqlite3.Error, ValueError):
            current_app.logger.exception("Could not record staged bundle in project activity.")
            activity_warning = (
                "The bundle was staged, but its result could not be saved to project activity."
            )
    return jsonify({
        "ok": True,
        "result": {
            "target": _SUPPORTED_TARGETS[str(plan["target"])],
            "bundle": str(bundle_path),
            "file_count": len(files),
            "message": "Bundle staged only; no application was installed, started, or deployed to cloud infrastructure.",
            "activity_warning": activity_warning,
        },
    })


def _write_wpf_assets(bundle: zipfile.ZipFile) -> None:
    csproj = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>WinExe</OutputType>
    <TargetFramework>net8.0-windows</TargetFramework>
    <Nullable>enable</Nullable>
    <UseWPF>true</UseWPF>
    <ApplicationTitle>MasterChief DevOps Suite</ApplicationTitle>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Microsoft.Web.WebView2" Version="1.0.2210.55" />
  </ItemGroup>
</Project>
"""
    app_xaml = """<Application x:Class="MasterChief.Wpf.App"
             xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
             xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
             StartupUri="MainWindow.xaml">
    <Application.Resources>
    </Application.Resources>
</Application>
"""
    app_cs = """using System.Windows;

namespace MasterChief.Wpf
{
    public partial class App : Application
    {
    }
}
"""
    main_xaml = """<Window x:Class="MasterChief.Wpf.MainWindow"
        xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation"
        xmlns:x="http://schemas.microsoft.com/winfx/2006/xaml"
        xmlns:wv2="clr-namespace:Microsoft.Web.WebView2.Wpf;assembly=Microsoft.Web.WebView2.Wpf"
        Title="MasterChief DevOps Suite" Height="840" Width="1320"
        Background="#0B1220" WindowStartupLocation="CenterScreen">
    <Grid>
        <wv2:WebView2 Name="webView" Source="http://localhost:8080" />
    </Grid>
</Window>
"""
    main_cs = """using System;
using System.Diagnostics;
using System.IO;
using System.Windows;

namespace MasterChief.Wpf
{
    public partial class MainWindow : Window
    {
        private Process? _serverProcess;

        public MainWindow()
        {
            InitializeComponent();
            Loaded += MainWindow_Loaded;
            Closed += MainWindow_Closed;
        }

        private async void MainWindow_Loaded(object sender, RoutedEventArgs e)
        {
            StartServer();
            await webView.EnsureCoreWebView2Async();
            webView.CoreWebView2.Navigate("http://localhost:8080");
        }

        private void StartServer()
        {
            try
            {
                var repoRoot = AppDomain.CurrentDomain.BaseDirectory;
                var pythonPath = Path.Combine(repoRoot, ".venv", "Scripts", "python.exe");
                var mainPy = Path.Combine(repoRoot, "main.py");

                if (!File.Exists(pythonPath)) pythonPath = "python";
                if (File.Exists(mainPy))
                {
                    _serverProcess = Process.Start(new ProcessStartInfo
                    {
                        FileName = pythonPath,
                        Arguments = $"\\"{mainPy}\\" --port 8080",
                        CreateNoWindow = true,
                        UseShellExecute = false
                    });
                }
            }
            catch { }
        }

        private void MainWindow_Closed(object? sender, EventArgs e)
        {
            try { _serverProcess?.Kill(); } catch { }
        }
    }
}
"""
    build_script = """Write-Host "Building MasterChief WPF Desktop Application..."
dotnet publish MasterChief.Wpf.csproj -c Release -r win-x64 --self-contained -o ./bin/desktop-release
Write-Host "WPF desktop application built at ./bin/desktop-release/MasterChief.Wpf.exe"
"""
    readme = """# MasterChief WPF Desktop Application

This bundle includes the C# / .NET 8 WPF Desktop Client wrapper for MasterChief.

## How to Build:
1. Ensure .NET 8 SDK is installed on Windows.
2. Run the build script in PowerShell:
```powershell
.\\Build-Wpf.ps1
```
Or execute dotnet publish:
```powershell
dotnet publish MasterChief.Wpf.csproj -c Release -r win-x64 --self-contained -o bin/desktop-release
```
The resulting executable embeds WebView2 and connects to MasterChief.
"""
    bundle.writestr("wpf/MasterChief.Wpf.csproj", csproj)
    bundle.writestr("wpf/App.xaml", app_xaml)
    bundle.writestr("wpf/App.xaml.cs", app_cs)
    bundle.writestr("wpf/MainWindow.xaml", main_xaml)
    bundle.writestr("wpf/MainWindow.xaml.cs", main_cs)
    bundle.writestr("wpf/Build-Wpf.ps1", build_script)
    bundle.writestr("wpf/README.md", readme)


def _write_exe_assets(bundle: zipfile.ZipFile) -> None:
    spec = """# -*- mode: python ; coding: utf-8 -*-
datas = [
    ('templates', 'templates'),
    ('static', 'static'),
    ('blueprints', 'blueprints'),
    ('managers', 'managers'),
    ('data', 'data'),
    ('features', 'features'),
    ('pipelines.html', '.'),
    ('azure_studio.html', '.'),
    ('cloud_dashboard.html', '.'),
    ('deploy_center.html', '.'),
]

a = Analysis(
    ['exe/launcher.py'],
    pathex=['.'],
    binaries=[],
    datas=datas,
    hiddenimports=['jinja2', 'werkzeug', 'flask', 'yaml'],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='MasterChief',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
"""
    launcher = """\"\"\"MasterChief Standalone Windows Executable Bootstrap Launcher.\"\"\"
import os
import sys
import webbrowser
from pathlib import Path

if getattr(sys, 'frozen', False):
    bundle_dir = Path(sys._MEIPASS)
else:
    bundle_dir = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(bundle_dir))
os.chdir(str(bundle_dir))

def main():
    import main as app_module
    port = int(os.environ.get('PORT', 8080))
    host = os.environ.get('BIND_ADDRESS', '127.0.0.1')
    print(f"Starting MasterChief Standalone Executable on http://{host}:{port}...")
    webbrowser.open(f"http://{host}:{port}")
    app_module.app.run(host=host, port=port, debug=False)

if __name__ == '__main__':
    main()
"""
    build_script = """Write-Host "Building MasterChief Standalone Executable (EXE)..."
python -m pip install --upgrade pyinstaller
pyinstaller --clean exe/masterchief.spec
Write-Host "Standalone executable generated at ./dist/MasterChief.exe"
"""
    launcher_bat = """@echo off
title MasterChief DevOps Suite
echo Launching MasterChief Desktop...
if exist "dist\\MasterChief.exe" (
    start "" "dist\\MasterChief.exe"
) else (
    python main.py --host 127.0.0.1 --port 8080
)
"""
    readme = """# MasterChief Standalone Windows Executable (EXE)

This bundle includes turnkey PyInstaller packaging configuration to build a single-file standalone Windows `.exe`.

## How to Build:
Run the build script in PowerShell:
```powershell
.\\Build-Exe.ps1
```
Or run PyInstaller:
```powershell
pyinstaller --clean exe/masterchief.spec
```
The compiled single-file binary will be generated at `dist/MasterChief.exe`.
"""
    bundle.writestr("exe/masterchief.spec", spec)
    bundle.writestr("exe/launcher.py", launcher)
    bundle.writestr("exe/Build-Exe.ps1", build_script)
    bundle.writestr("exe/MasterChief-Launcher.bat", launcher_bat)
    bundle.writestr("exe/README.md", readme)


def _write_pypi_assets(bundle: zipfile.ZipFile) -> None:
    build_script = """Write-Host "Building MasterChief PyPI package distribution (wheel and sdist)..."
python -m pip install --upgrade build twine
python -m build --sdist --wheel --outdir dist/pypi
Write-Host "PyPI release artifacts ready under ./dist/pypi/"
"""
    readme = """# MasterChief PyPI Release Distribution

This bundle includes packaging automation to build and publish MasterChief to the Python Package Index (PyPI).

## Build Wheels & Sdist:
```powershell
.\\Build-PyPI.ps1
```

## Validate and Upload with Twine:
```powershell
python -m twine check dist/pypi/*
python -m twine upload dist/pypi/*
```
"""
    bundle.writestr("pypi/Build-PyPI.ps1", build_script)
    bundle.writestr("pypi/README.md", readme)
