"""The private links file (``calsync.env``) that sits next to ``calsync.yaml``.

Calendar links and passwords are stored here instead of in the config, as
``NAME=value`` lines. The config refers to them as ``${NAME}``. Values in this
file take priority over environment variables of the same name.

This file is listed in .gitignore. Never commit or share it.
"""
from __future__ import annotations

import os
import stat
from pathlib import Path

HEADER = (
    "# calsync private links and passwords.\n"
    "# Anyone with these links can read your calendars: never share or commit this file.\n"
    "# Edit with 'calsync setup', or by hand as NAME=value lines.\n"
)


def env_path_for(config_path: Path) -> Path:
    return Path(config_path).with_suffix(".env")


def load_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    path = Path(path)
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            values[key] = value
    return values


def save_env_file(path: Path, values: dict[str, str]) -> None:
    path = Path(path)
    lines = [HEADER]
    for key in sorted(values):
        lines.append(f"{key}={values[key]}\n")
    path.write_text("".join(lines), encoding="utf-8")
    try:  # owner-only on macOS/Linux; harmless on Windows
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def apply_env_file(config_path: Path) -> None:
    """Load calsync.env (if present) into the environment for this run."""
    for key, value in load_env_file(env_path_for(config_path)).items():
        os.environ[key] = value
