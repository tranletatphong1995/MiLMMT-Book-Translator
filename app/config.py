from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path


def _exe_dir() -> Path:
    """Thư mục chứa exe (frozen) hoặc thư mục gốc project (dev)."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def is_portable() -> bool:
    """True nếu có thư mục bundled_model/ cạnh exe — bản portable."""
    return (_exe_dir() / "bundled_model").is_dir()


BUNDLED_MODEL_DIR = _exe_dir() / "bundled_model"
BUNDLED_BACKEND_DIR = _exe_dir() / "bundled_backend"


APP_DIR_NAME = "MiLMMTBookTranslator"
MODEL_REPO = "mradermacher/MiLMMT-46-4B-v0.1-GGUF"
MODEL_FILENAME = "MiLMMT-46-4B-v0.1.Q4_K_M.gguf"
MODEL_URL = (
    "https://huggingface.co/mradermacher/MiLMMT-46-4B-v0.1-GGUF/resolve/main/"
    + MODEL_FILENAME
    + "?download=true"
)
LLAMA_RELEASE_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"
LLAMA_FALLBACK_TAG = "b10276"
DEFAULT_PORT = 18080


def app_data_dir() -> Path:
    if sys.platform == "win32":
        root = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        root = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share"))
    path = root / APP_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class Settings:
    backend: str = "auto"  # auto, cuda12, vulkan, cpu
    source_language: str = "Chinese (Simplified)"
    context_size: int = 4096
    max_chars_per_segment: int = 800
    batch_segments: int = 2
    max_new_tokens: int = 2048
    max_retries: int = 2
    gpu_layers: int = 99
    cpu_threads: int = max(2, (os.cpu_count() or 8) - 2)
    server_port: int = DEFAULT_PORT
    auto_export: bool = True
    chinese_ratio_retry: float = 0.18

    @classmethod
    def load(cls) -> "Settings":
        path = app_data_dir() / "settings.json"
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            valid = {k: v for k, v in raw.items() if k in cls.__dataclass_fields__}
            return cls(**valid)
        except Exception:
            return cls()

    def save(self) -> None:
        path = app_data_dir() / "settings.json"
        path.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=2), encoding="utf-8")


DATA_DIR = app_data_dir()
DB_PATH = DATA_DIR / "translator.sqlite3"
MODEL_DIR = DATA_DIR / "models"
BACKEND_DIR = DATA_DIR / "llama_backend"
LOG_DIR = DATA_DIR / "logs"
EXPORT_DIR = DATA_DIR / "exports"
for _p in (MODEL_DIR, BACKEND_DIR, LOG_DIR, EXPORT_DIR):
    _p.mkdir(parents=True, exist_ok=True)
