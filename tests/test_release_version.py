import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.check_version import VersionError, check_versions


SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "check_version.py"
pytestmark = pytest.mark.skipif(
    sys.version_info < (3, 11), reason="release metadata checker requires Python 3.11+ tomllib"
)


def write_project(root, versions):
    root.mkdir(parents=True, exist_ok=True)
    python_version, lock_version, frontend_version, npm_lock_version, npm_root_version = versions
    (root / "pyproject.toml").write_text(
        f'[project]\nname = "dns-orchestrator"\nversion = "{python_version}"\n',
        encoding="utf-8",
    )
    (root / "uv.lock").write_text(
        f'[[package]]\nname = "dns-orchestrator"\nversion = "{lock_version}"\n',
        encoding="utf-8",
    )
    frontend = root / "frontend"
    frontend.mkdir(exist_ok=True)
    (frontend / "package.json").write_text(
        json.dumps({"name": "dns-orchestrator-frontend", "version": frontend_version}),
        encoding="utf-8",
    )
    (frontend / "package-lock.json").write_text(
        json.dumps(
            {
                "name": "dns-orchestrator-frontend",
                "version": npm_lock_version,
                "packages": {
                    "": {
                        "name": "dns-orchestrator-frontend",
                        "version": npm_root_version,
                    }
                },
            }
        ),
        encoding="utf-8",
    )


def versions(*overrides):
    values = ["1.2.3"] * 5
    for index, value in overrides:
        values[index] = value
    return values


def test_accepts_consistent_project_versions_and_matching_tag(tmp_path):
    write_project(tmp_path, versions())

    assert check_versions(tmp_path, tag="v1.2.3") == "1.2.3"


@pytest.mark.parametrize(
    ("index", "value", "source"),
    [
        (1, "1.2.4", "uv.lock"),
        (2, "1.2.4", "frontend/package.json"),
        (3, "1.2.4", "frontend/package-lock.json"),
        (4, "1.2.4", "frontend/package-lock.json"),
    ],
)
def test_rejects_mismatched_project_versions(tmp_path, index, value, source):
    write_project(tmp_path, versions((index, value)))

    with pytest.raises(VersionError, match=source):
        check_versions(tmp_path)


@pytest.mark.parametrize("tag", ["1.2.3", "v1.2", "v1.2.3-rc.1", "v1.2.4"])
def test_rejects_invalid_or_mismatched_tag(tmp_path, tag):
    write_project(tmp_path, versions())

    with pytest.raises(VersionError, match="tag"):
        check_versions(tmp_path, tag=tag)


def test_cli_reports_invalid_tag_to_stderr_and_exits_nonzero(tmp_path):
    write_project(tmp_path, versions())

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--tag", "release-1.2.3"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "tag" in result.stderr.lower()
    assert result.stdout == ""


def test_cli_outputs_version_for_consistent_metadata(tmp_path):
    write_project(tmp_path, versions())

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path), "--tag", "v1.2.3"],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0
    assert result.stdout == "1.2.3\n"
    assert result.stderr == ""


@pytest.mark.parametrize("metadata", ["", "[[package]]\nname = 'another-project'\nversion = '1.2.3'\n"])
def test_rejects_missing_project_in_uv_lock(tmp_path, metadata):
    write_project(tmp_path, versions())
    (tmp_path / "uv.lock").write_text(metadata, encoding="utf-8")

    with pytest.raises(VersionError, match="uv.lock"):
        check_versions(tmp_path)


def test_cli_reports_missing_metadata_file_without_traceback(tmp_path):
    write_project(tmp_path, versions())
    (tmp_path / "frontend" / "package.json").unlink()

    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 1
    assert "package.json" in result.stderr
    assert "Traceback" not in result.stderr
