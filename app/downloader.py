from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Callable

import requests

from .config import (
    BACKEND_DIR, BUNDLED_BACKEND_DIR, BUNDLED_MODEL_DIR, LLAMA_FALLBACK_TAG,
    LLAMA_RELEASE_API, MODEL_DIR, MODEL_FILENAME, MODEL_URL,
)

Progress = Callable[[str, int, int], None]


def _emit(cb: Progress | None, label: str, done: int, total: int) -> None:
    if cb:
        cb(label, done, total)


def download_resumable(url: str, target: Path, cb: Progress | None = None, label: str = "Đang tải") -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(target.suffix + ".part")
    existing = temp.stat().st_size if temp.exists() else 0
    headers = {"User-Agent": "MiLMMT-Book-Translator/1.0"}
    if existing:
        headers["Range"] = f"bytes={existing}-"
    with requests.get(url, stream=True, timeout=(20, 180), headers=headers, allow_redirects=True) as r:
        if r.status_code == 416 and temp.exists():
            temp.replace(target)
            return target
        r.raise_for_status()
        if existing and r.status_code != 206:
            existing = 0
            temp.unlink(missing_ok=True)
        total = int(r.headers.get("content-length", "0")) + existing
        mode = "ab" if existing else "wb"
        done = existing
        with temp.open(mode) as f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                f.write(chunk)
                done += len(chunk)
                _emit(cb, label, done, total)
    temp.replace(target)
    return target


def ensure_model(cb: Progress | None = None) -> Path:
    # 1. Model đã có trong app_data
    target = MODEL_DIR / MODEL_FILENAME
    if target.exists() and target.stat().st_size > 1_000_000_000:
        return target
    # 2. Bản portable: dùng trực tiếp bundled model (không copy)
    bundled = BUNDLED_MODEL_DIR / MODEL_FILENAME
    if bundled.exists() and bundled.stat().st_size > 1_000_000_000:
        return bundled
    # 3. Fallback: tải online
    partial = target.with_suffix(target.suffix + ".part")
    already = partial.stat().st_size if partial.exists() else 0
    free = shutil.disk_usage(MODEL_DIR).free
    required = max(1_500_000_000, 3_400_000_000 - already)
    if free < required:
        raise RuntimeError(f"Không đủ dung lượng trống để tải model. Cần thêm khoảng {required / 1024**3:.1f} GB.")
    return download_resumable(MODEL_URL, target, cb, "Tải model MiLMMT Q4_K_M")


def has_nvidia_gpu() -> bool:
    try:
        result = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=8, creationflags=0x08000000 if sys.platform == "win32" else 0)
        return result.returncode == 0 and "GPU" in result.stdout
    except Exception:
        return False


def _latest_assets() -> tuple[str, list[dict]]:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "MiLMMT-Book-Translator/1.0"}
    try:
        r = requests.get(LLAMA_RELEASE_API, timeout=30, headers=headers)
        r.raise_for_status()
        data = r.json()
        return data["tag_name"], data.get("assets", [])
    except Exception:
        tag = LLAMA_FALLBACK_TAG
        base = f"https://github.com/ggml-org/llama.cpp/releases/download/{tag}"
        names = [
            f"llama-{tag}-bin-win-cuda-12.4-x64.zip",
            "cudart-llama-bin-win-cuda-12.4-x64.zip",
            f"llama-{tag}-bin-win-vulkan-x64.zip",
            f"llama-{tag}-bin-win-cpu-x64.zip",
        ]
        return tag, [{"name": n, "browser_download_url": f"{base}/{n}"} for n in names]


def _pick_assets(assets: list[dict], mode: str) -> list[dict]:
    if mode == "cuda12":
        main = next((a for a in assets if "bin-win-cuda-12.4-x64.zip" in a["name"] and not a["name"].startswith("cudart-")), None)
        runtime = next((a for a in assets if a["name"].startswith("cudart-") and "cuda-12.4-x64.zip" in a["name"]), None)
        if main:
            return [x for x in (main, runtime) if x]
    if mode == "vulkan":
        item = next((a for a in assets if "bin-win-vulkan-x64.zip" in a["name"]), None)
        if item:
            return [item]
    item = next((a for a in assets if "bin-win-cpu-x64.zip" in a["name"]), None)
    return [item] if item else []


def ensure_backend(mode: str = "auto", cb: Progress | None = None) -> tuple[Path, str]:
    # 1. Kiểm tra app_data (đã tải/cài trước đó)
    existing = list(BACKEND_DIR.rglob("llama-server.exe"))
    marker = BACKEND_DIR / "backend_mode.txt"
    if existing:
        actual = marker.read_text(encoding="utf-8").strip() if marker.exists() else "unknown"
        if mode == "auto" or actual == mode:
            return existing[0], actual
    # 2. Bản portable: tìm trong bundled_backend/
    if BUNDLED_BACKEND_DIR.is_dir():
        actual_mode = mode
        if mode == "auto":
            actual_mode = "cuda12" if has_nvidia_gpu() else "vulkan"
        # Thử tìm backend theo thứ tự ưu tiên
        search_order = [actual_mode]
        if actual_mode not in ("vulkan", "cpu"):
            search_order.append("vulkan")
        if "cpu" not in search_order:
            search_order.append("cpu")
        for candidate in search_order:
            candidate_dir = BUNDLED_BACKEND_DIR / candidate
            servers = list(candidate_dir.rglob("llama-server.exe")) if candidate_dir.is_dir() else []
            if servers:
                return servers[0], candidate
    # 3. Fallback: tải online như cũ
    if sys.platform != "win32":
        raise RuntimeError("Gói dựng này tối ưu cho Windows 10/11 x64.")
    actual_mode = mode
    if mode == "auto":
        actual_mode = "cuda12" if has_nvidia_gpu() else "vulkan"
    tag, assets = _latest_assets()
    selected = _pick_assets(assets, actual_mode)
    if not selected and actual_mode != "cpu":
        actual_mode = "cpu"
        selected = _pick_assets(assets, "cpu")
    if not selected:
        raise RuntimeError("Không tìm thấy gói llama.cpp Windows phù hợp.")
    shutil.rmtree(BACKEND_DIR, ignore_errors=True)
    BACKEND_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        for asset in selected:
            archive = td_path / asset["name"]
            download_resumable(asset["browser_download_url"], archive, cb, f"Tải llama.cpp {actual_mode}")
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(BACKEND_DIR)
    servers = list(BACKEND_DIR.rglob("llama-server.exe"))
    if not servers:
        raise RuntimeError("Đã tải backend nhưng không tìm thấy llama-server.exe")
    marker.write_text(actual_mode, encoding="utf-8")
    return servers[0], actual_mode
