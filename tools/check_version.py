#!/usr/bin/env python3
"""Validate that release version metadata stays in sync."""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Optional, Sequence

try:
    import tomllib
except ImportError:  # Python 3.9 and 3.10
    tomllib = None


class VersionError(ValueError):
    """Raised when project version metadata is missing or inconsistent."""


TAG_PATTERN = re.compile(r"^v[0-9]+\.[0-9]+\.[0-9]+$")


def _read_toml(path: Path):
    if tomllib is None:
        raise VersionError("version check requires Python 3.11 or newer (tomllib)")
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        raise VersionError("cannot read {}: {}".format(path.name, exc)) from exc


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise VersionError("cannot read {}: {}".format(path.name, exc)) from exc


def _version(value, source: str) -> str:
    if not isinstance(value, str) or not value:
        raise VersionError("{} must contain a non-empty version string".format(source))
    return value


def check_versions(root: Path, tag: Optional[str] = None) -> str:
    """Validate release metadata below root and return the project version."""
    root = Path(root)
    project = _read_toml(root / "pyproject.toml").get("project")
    if not isinstance(project, dict):
        raise VersionError("pyproject.toml is missing [project]")
    project_version = _version(project.get("version"), "pyproject.toml [project].version")

    lock = _read_toml(root / "uv.lock")
    lock_packages = lock.get("package")
    if not isinstance(lock_packages, list):
        raise VersionError("uv.lock is missing [[package]] entries")
    project_packages = [
        package
        for package in lock_packages
        if isinstance(package, dict) and package.get("name") == "dns-orchestrator"
    ]
    if len(project_packages) != 1:
        raise VersionError(
            "uv.lock must contain exactly one dns-orchestrator package (found {})".format(
                len(project_packages)
            )
        )
    lock_version = _version(project_packages[0].get("version"), "uv.lock dns-orchestrator.version")

    frontend = _read_json(root / "frontend" / "package.json")
    if not isinstance(frontend, dict):
        raise VersionError("frontend/package.json must contain a JSON object")
    frontend_version = _version(frontend.get("version"), "frontend/package.json version")

    npm_lock = _read_json(root / "frontend" / "package-lock.json")
    if not isinstance(npm_lock, dict):
        raise VersionError("frontend/package-lock.json must contain a JSON object")
    npm_packages = npm_lock.get("packages")
    if not isinstance(npm_packages, dict) or not isinstance(npm_packages.get(""), dict):
        raise VersionError('frontend/package-lock.json is missing packages[""]')
    npm_lock_version = _version(
        npm_lock.get("version"), "frontend/package-lock.json version"
    )
    npm_root_version = _version(
        npm_packages[""].get("version"), 'frontend/package-lock.json packages[""].version'
    )

    versions = {
        "pyproject.toml": project_version,
        "uv.lock": lock_version,
        "frontend/package.json": frontend_version,
        "frontend/package-lock.json": npm_lock_version,
        'frontend/package-lock.json packages[""]': npm_root_version,
    }
    mismatches = [
        "{}={}".format(source, version)
        for source, version in versions.items()
        if version != project_version
    ]
    if mismatches:
        raise VersionError(
            "version metadata does not match pyproject.toml ({}; expected {})".format(
                ", ".join(mismatches), project_version
            )
        )

    if tag is not None:
        if not TAG_PATTERN.fullmatch(tag):
            raise VersionError("tag must use the exact vMAJOR.MINOR.PATCH format: {}".format(tag))
        if tag != "v" + project_version:
            raise VersionError(
                "tag {} does not match project version {}".format(tag, project_version)
            )

    return project_version


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="project root (defaults to the directory containing this script's parent)",
    )
    parser.add_argument("--tag", help="optional release tag to validate, for example v0.1.0")
    args = parser.parse_args(argv)

    try:
        version = check_versions(args.root, tag=args.tag)
    except VersionError as exc:
        print("Version check failed: {}".format(exc), file=sys.stderr)
        return 1
    print(version)
    return 0


if __name__ == "__main__":
    sys.exit(main())
