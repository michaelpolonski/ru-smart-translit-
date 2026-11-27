"""Configuration management for RuSmartTranslit."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "ru-smart-translit"
DATA_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "ru-smart-translit"
CONFIG_FILE = CONFIG_DIR / "config.json"
DEFAULT_DB_PATH = DATA_DIR / "dictionary.sqlite3"

DEFAULT_ENGLISH_EXCEPTIONS = [
    "fedora",
    "kde",
    "plasma",
    "wayland",
    "linux",
    "ubuntu",
    "arch",
    "gnome",
    "ibus",
    "fcitx",
    "git",
    "github",
    "gitlab",
    "docker",
    "python",
    "rust",
    "node",
    "npm",
    "cargo",
    "cmake",
    "ollama",
    "nvidia",
    "cuda",
    "vulkan",
    "firefox",
    "chrome",
    "chromium",
    "vscode",
    "telegram",
    "discord",
    "ssh",
    "http",
    "https",
    "localhost",
    "api",
    "json",
    "yaml",
    "sql",
    "sqlite",
    "html",
    "css",
    "js",
    "ts",
    "ai",
    "llm",
    "gpu",
    "cpu",
    "ram",
    "ssd",
    "usb",
    "wifi",
    "bluetooth",
    "sudo",
    "dnf",
    "rpm",
    "flatpak",
    "systemd",
    "bash",
    "zsh",
    "konsole",
    "dolphin",
    "kate",
    "ok",
]


@dataclass
class AppConfig:
    """User configuration persisted to ~/.config/ru-smart-translit/config.json."""

    enabled: bool = True
    # Direct continuous online commit (works in 100% of Electron/XWayland/Wayland apps without preedit freezes)
    direct_mode: bool = True
    # "off" | "hotkey" | "auto"
    ai_mode: str = "auto"
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:1.5b"
    ollama_keep_alive: str = "30m"
    ai_word_timeout_ms: int = 600
    ai_phrase_timeout_ms: int = 2500
    # "smart" | "gost" | "yandex"
    translit_style: str = "smart"
    max_candidates: int = 5
    auto_learn: bool = True
    preserve_urls_and_paths: bool = True
    english_exceptions: list[str] = field(default_factory=lambda: list(DEFAULT_ENGLISH_EXCEPTIONS))

    def save(self, path: Path = CONFIG_FILE) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path = CONFIG_FILE) -> AppConfig:
        if not path.exists():
            cfg = cls()
            try:
                cfg.save(path)
            except OSError:
                pass
            return cfg
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
            filtered = {k: v for k, v in raw.items() if k in valid_keys}
            return cls(**filtered)
        except Exception:
            return cls()
