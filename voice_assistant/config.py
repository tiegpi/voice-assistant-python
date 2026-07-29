from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "default.yaml"

# Config keys whose values are filesystem paths relative to paths.project_dir.
# Listed as dot-separated paths for readability.
_RELATIVE_PATH_KEYS = frozenset(
    [
        "models.asr.tokens",
        "models.asr.encoder",
        "models.asr.decoder",
        "models.asr.joiner",
        "models.tts.acoustic_model",
        "models.tts.vocoder",
        "models.tts.lexicon",
        "models.tts.tokens",
        "models.tts.data_dir",
        "models.kws.tokens",
        "models.kws.encoder",
        "models.kws.decoder",
        "models.kws.joiner",
        "models.kws.keywords_file",
    ]
)


def _resolve_config_paths(config: dict[str, Any]) -> None:
    """Resolve relative paths against ``paths.project_dir`` in-place."""
    project_dir = Path(config["paths"]["project_dir"])

    for dotted_key in _RELATIVE_PATH_KEYS:
        *parts, leaf = dotted_key.split(".")
        node: dict[str, Any] = config
        for part in parts:
            node = node.get(part, {})
        if leaf in node and isinstance(val := node[leaf], str):
            node[leaf] = str(project_dir / val)


def load_config(path: str | Path | None = None) -> dict[str, Any]:
    config_path = Path(path) if path else DEFAULT_CONFIG
    with config_path.open("r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    _resolve_config_paths(config)
    return config
