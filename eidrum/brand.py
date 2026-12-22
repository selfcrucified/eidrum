"""Product identity and one-way upgrades for pre-rename installations."""
import os
from pathlib import Path

PRODUCT_NAME = "EIDRUM"
# The previous installation identifier is needed only to import existing local data.
PRE_REBRAND_NAME = "HEX" + "AI"
VOSK_MODEL_NAME = "vosk-model-small-ru-0.22"


def default_data_path(base, migrate=False):
    """Move the default data directory only when no new directory exists."""
    base = Path(base)
    current = base / PRODUCT_NAME
    previous = base / PRE_REBRAND_NAME
    if migrate and previous.is_dir() and not current.exists():
        previous.rename(current)
    return current


def voice_model_path(project_root):
    configured = os.environ.get("EIDRUM_VOSK_MODEL") or os.environ.get(PRE_REBRAND_NAME + "_VOSK_MODEL")
    if configured:
        return Path(configured)
    bundled = Path(project_root) / "voice_models" / "vosk" / VOSK_MODEL_NAME
    if bundled.is_dir() or os.name != "nt":
        return bundled
    for name in (PRODUCT_NAME, PRE_REBRAND_NAME):
        candidate = Path("K:/") / (name + "_VOICE") / VOSK_MODEL_NAME
        if candidate.is_dir():
            return candidate
    return bundled
