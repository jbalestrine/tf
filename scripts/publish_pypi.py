#!/usr/bin/env python3
"""
Cross-platform PyPI build & release helper for MasterChief branches:
  - Branch 'android'              -> package 'masterchief-android' (tag: android-vX.Y.Z)
  - Branch 'new-feature-requests' -> package 'masterchief'         (tag: vX.Y.Z)
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SETUP_PY = ROOT / "setup.py"


def run(cmd: list[str], env: dict[str, str] | None = None) -> str:
    res = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True)
    if res.returncode != 0:
        print(res.stdout)
        print(res.stderr, file=sys.stderr)
        sys.exit(res.returncode)
    return res.stdout.strip()


def current_branch() -> str:
    return run(["git", "rev-parse", "--abbrev-ref", "HEAD"])


def get_current_version() -> str:
    txt = SETUP_PY.read_text(encoding="utf-8")
    m = re.search(r'version\s*=\s*["\']([^"\']+)["\']', txt)
    if not m:
        sys.exit("Could not find version= in setup.py")
    return m.group(1)


def bump_patch(version: str) -> str:
    parts = version.split(".")
    parts[-1] = str(int(parts[-1]) + 1)
    return ".".join(parts)


def set_version(new_version: str) -> None:
    txt = SETUP_PY.read_text(encoding="utf-8")
    updated, count = re.subn(
        r'(version\s*=\s*["\'])([^"\']+)(["\'])',
        rf"\g<1>{new_version}\g<3>",
        txt,
        count=1,
    )
    if count != 1:
        sys.exit("Failed to update version in setup.py")
    SETUP_PY.write_text(updated, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and publish MasterChief branch to PyPI")
    parser.add_argument("--version", help="Explicit version (e.g. 4.1.0). Defaults to auto-bumping patch.")
    parser.add_argument("--name", help="Override PyPI package name (default: auto-detected from branch)")
    parser.add_argument("--publish", action="store_true", help="Upload to PyPI and push git tag (default is dry-run)")
    args = parser.parse_args()

    branch = current_branch()
    pkg_name = args.name or ("masterchief-android" if branch == "android" else "masterchief")
    tag_prefix = "android-v" if pkg_name == "masterchief-android" else "v"

    old_ver = get_current_version()
    new_ver = args.version or bump_patch(old_ver)
    tag_name = f"{tag_prefix}{new_ver}"

    print(f"Branch:       {branch}")
    print(f"Package Name: {pkg_name}")
    print(f"Version:      {old_ver} -> {new_ver}")
    print(f"Git Tag:      {tag_name}")
    print(f"Mode:         {'LIVE PUBLISH' if args.publish else 'DRY RUN (no upload)'}\n")

    if args.version or args.publish:
        set_version(new_ver)

    for folder in ("dist", "build"):
        target = ROOT / folder
        if target.exists():
            shutil.rmtree(target)
    for egg in ROOT.glob("*.egg-info"):
        shutil.rmtree(egg)

    env = os.environ.copy()
    env["MC_PACKAGE_NAME"] = pkg_name

    print("=== Building wheel and sdist ===")
    run([sys.executable, "-m", "build"], env=env)

    print("=== Validating metadata with twine check ===")
    print(run([sys.executable, "-m", "twine", "check", "dist/*"], env=env))

    if not args.publish:
        print("\nDry run passed! Run again with --publish to commit, tag, and upload to PyPI.")
        return

    print("=== Committing version bump & pushing tag ===")
    run(["git", "add", "setup.py"])
    run(["git", "commit", "-m", f"Release {pkg_name} {new_ver}"])
    run(["git", "tag", tag_name])
    run(["git", "push", "origin", branch])
    run(["git", "push", "origin", tag_name])

    print("=== Uploading to PyPI ===")
    run([sys.executable, "-m", "twine", "upload", "dist/*"], env=env)
    print(f"\nSuccessfully published {pkg_name}=={new_ver} to PyPI!")


if __name__ == "__main__":
    main()
