"""CRtrainer configuration. Dotted INI sections, JSON scalars and arrays."""
from __future__ import annotations

import configparser
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "dobot_config" / "teleop.ini"


def path_for(config_dir=None):
    if not config_dir:
        return CONFIG_PATH
    p = Path(config_dir)
    return p if p.name == "teleop.ini" else p / "teleop.ini"


def encode(data):
    lines = ["; CR5A | UTF-8 | Keep double quotes around strings, including camera serials.",
             "; master_hand.safety overrides safety only for physical leader operation.",
             "; Back up local calibration before updating this file."]
    def section(name, values):
        lines.extend(["", f"[{name}]"])
        for k, value in values.items():
            if not isinstance(value, dict):
                lines.append(f"{k} = {json.dumps(value, ensure_ascii=False, allow_nan=False)}")
        for k, value in values.items():
            if isinstance(value, dict):
                section(f"{name}.{k}", value)
    for name, values in data.items():
        section(name, values)
    return "\n".join(lines) + "\n"


def read_ini(config_dir=None):
    parser = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    parser.optionxform = str
    with path_for(config_dir).open(encoding="utf-8-sig") as f:
        parser.read_file(f)
    result = {}
    for section in parser.sections():
        values = result
        for key in section.split("."):
            values = values.setdefault(key, {})
        for name, value in parser.items(section):
            try:
                values[name] = json.loads(value)
            except ValueError as exc:
                raise ValueError(f"teleop.ini [{section}] {name}: invalid value") from exc
    for section in ("robot_network", "robot", "camera", "cameras", "safety", "master_hand"):
        if not result.get(section):
            raise ValueError(f"teleop.ini missing [{section}]")
    return result


def _deep_merge(base, overlay):
    result = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_project_config(config_dir=None):
    config = read_ini(config_dir)
    del config["master_hand"]
    return config


def load_master_project_config(config_dir=None):
    config = read_ini(config_dir)
    config["safety"] = _deep_merge(config["safety"], config["master_hand"].get("safety", {}))
    return config


def revision(path=CONFIG_PATH):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def _locked(directory):
    if os.name == "posix":
        import fcntl
        fd = os.open(directory, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)
    else:
        yield


def update_config(changes, config_dir=None, expected=None):
    path = path_for(config_dir)
    with _locked(path.parent):
        if expected and revision(path) != expected:
            raise ValueError("配置已改变，请重新读取。")
        current = read_ini(path)
        merged = _deep_merge(current, changes)
        if current == merged:
            return path
        backup = path.parent.parent / "outputs" / "config_backups"
        backup.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=backup, prefix="teleop-", suffix=".ini", delete=False) as b:
            b.write(path.read_bytes())
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".teleop-", delete=False) as f:
            tmp = Path(f.name)
            f.write(encode(merged).encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        try:
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    return path


def update_runtime_master(updates, config_dir=None):
    return update_config({"master_hand": updates}, config_dir)
