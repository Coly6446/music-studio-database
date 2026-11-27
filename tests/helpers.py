"""
Shared helpers for the tests.

build_project() runs the real scripts (generate_fake_data.py, export_data.py)
exactly as you would from the command line, but pointed at a temporary folder,
so the tests never touch your real studio.db or CSV files.
"""

import os
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))


def run_script(name, folder):
    """Run one of the project's scripts against a temporary folder."""
    env = dict(os.environ, STUDIO_DB=str(Path(folder) / "studio.db"),
               STUDIO_EXPORT_DIR=str(folder))
    result = subprocess.run([sys.executable, str(PROJECT / name)], cwd=PROJECT, env=env,
                            capture_output=True, text=True, timeout=300)
    if result.returncode != 0:
        raise AssertionError(f"{name} failed:\n{result.stderr}")
    return result.stdout


def build_project(folder, export=True):
    """Generate the fake data (and optionally export it) into folder.
    Returns the path of the new database."""
    run_script("generate_fake_data.py", folder)
    if export:
        run_script("export_data.py", folder)
    return Path(folder) / "studio.db"


def read_sql_statements(path):
    """Split a .sql file into its statements, skipping comments and sqlite3 dot-commands."""
    lines = [ln for ln in Path(path).read_text().splitlines()
             if not ln.strip().startswith(("--", "."))]
    return [s.strip() for s in "\n".join(lines).split(";") if s.strip()]
