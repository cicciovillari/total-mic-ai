"""Configuration: default.yaml (next to the code) + the user's ~/.config/mic-ai/config.yaml."""
import copy
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
DEFAULT_FILE = HERE / "default.yaml"
CFG_DIR = Path.home() / ".config/mic-ai"
CFG_FILE = CFG_DIR / "config.yaml"

HEADER = ("# mic-ai configuration. You can edit it by hand; after editing run: mic-ai setup\n"
          "# (missing values are taken from default.yaml in the program folder)\n")

# Source keys used before 0.1.0 (pre-release). If a user file still has them, the old
# 'sources' block, the old calibration steps and the old myvoice source are dropped so the
# new defaults apply. Interface names, not tunables.
LEGACY_SOURCE_KEYS = ("voci", "frontale", "mia_voce")
LEGACY_NODE_PREFIX = "mic_ai_"


def merge(base, over):
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def path(cfg, key):
    """Path from cfg['paths'][key] with ~ expanded."""
    return Path(cfg["paths"][key]).expanduser()


def _migrate_legacy_names(user):
    """Remove pre-release Italian source names from a user config (see LEGACY_SOURCE_KEYS)."""
    src = user.get("sources") or {}
    if not any(k in src for k in LEGACY_SOURCE_KEYS):
        return user
    user.pop("sources", None)
    (user.get("calibration") or {}).pop("steps", None)
    mv = user.get("myvoice") or {}
    if str(mv.get("source", "")).startswith(LEGACY_NODE_PREFIX):
        mv.pop("source")
    return user


def load():
    cfg = yaml.safe_load(DEFAULT_FILE.read_text())
    if CFG_FILE.exists():
        user = _migrate_legacy_names(yaml.safe_load(CFG_FILE.read_text()) or {})
        cfg = merge(cfg, user)
    return cfg


def save(cfg):
    """Save the full configuration (without the list of calibration steps, which stays in the defaults)."""
    CFG_DIR.mkdir(parents=True, exist_ok=True)
    defaults = yaml.safe_load(DEFAULT_FILE.read_text())
    out = copy.deepcopy(cfg)
    if out.get("calibration", {}).get("steps") == defaults["calibration"]["steps"]:
        out["calibration"].pop("steps")
    tmp = CFG_FILE.with_suffix(".tmp")
    tmp.write_text(HEADER + yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=120))
    tmp.replace(CFG_FILE)
