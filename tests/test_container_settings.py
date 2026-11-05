import os
import subprocess
import sys
from pathlib import Path


def test_sqlite_database_path_can_use_persistent_container_volume(tmp_path):
    database_path = tmp_path / "data" / "dns.sqlite3"
    environment = os.environ.copy()
    environment["DJANGO_DATABASE_PATH"] = str(database_path)
    environment["PYTHON_DOTENV_DISABLED"] = "1"
    environment["GODADDY_PAT_FILE"] = str(tmp_path / "missing-pat")
    project_root = Path(__file__).resolve().parents[1]

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from backend.config.settings import DATABASES; print(DATABASES['default']['NAME'])",
        ],
        cwd=project_root,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout.strip() == str(database_path)
