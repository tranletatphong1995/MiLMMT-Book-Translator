from __future__ import annotations

import json
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

import requests
import psutil

from .config import Settings
from .downloader import ensure_backend, ensure_model


class LlamaServer:
    def __init__(self, settings: Settings, log: Callable[[str], None], download_progress=None):
        self.settings = settings
        self.log = log
        self.download_progress = download_progress
        self.process: subprocess.Popen | None = None
        self.actual_backend = ""

    def _url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.settings.server_port}{path}"

    def is_ready(self) -> bool:
        try:
            r = requests.get(self._url("/health"), timeout=2)
            return r.status_code == 200
        except Exception:
            return False

    def start(self) -> None:
        if self.is_ready():
            self.log("Máy chủ dịch local đã sẵn sàng.")
            return
        model = ensure_model(self.download_progress)
        server, self.actual_backend = ensure_backend(self.settings.backend, self.download_progress)
        args = [
            str(server), "-m", str(model), "--host", "127.0.0.1", "--port", str(self.settings.server_port),
            "-c", str(self.settings.context_size), "-b", "512", "-ub", "128", "--parallel", "1",
            "--threads", str(self.settings.cpu_threads), "--no-webui",
        ]
        if self.actual_backend in {"cuda12", "vulkan"}:
            args += ["-ngl", str(self.settings.gpu_layers)]
        else:
            args += ["-ngl", "0"]
        log_path = server.parent / "llama-server.log"
        log_file = log_path.open("a", encoding="utf-8", errors="replace")
        flags = 0x08000000 if sys.platform == "win32" else 0
        self.process = subprocess.Popen(args, stdout=log_file, stderr=subprocess.STDOUT, creationflags=flags, cwd=server.parent)
        try:
            proc = psutil.Process(self.process.pid)
            if sys.platform == "win32":
                proc.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
        except Exception:
            pass
        self.log(f"Đang nạp model bằng backend {self.actual_backend}...")
        deadline = time.time() + 180
        while time.time() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError(f"llama-server dừng bất thường. Xem log: {log_path}")
            if self.is_ready():
                self.log("Model đã nạp xong và sẵn sàng dịch.")
                return
            time.sleep(1)
        self.stop()
        raise TimeoutError("Nạp model quá thời gian cho phép.")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None

    def _complete_once(self, prompt: str, max_tokens: int | None = None) -> str:
        payload = {
            "prompt": prompt,
            "n_predict": max_tokens or self.settings.max_new_tokens,
            "temperature": 0,
            "top_k": 1,
            "top_p": 1,
            "seed": 1,
            "cache_prompt": True,
            "stop": ["<end_of_turn>", "<eos>"],
        }
        r = requests.post(self._url("/completion"), json=payload, timeout=(10, 600))
        r.raise_for_status()
        data = r.json()
        if data.get("stopped_limit") or data.get("truncated"):
            raise RuntimeError("Kết quả bị cắt do chạm giới hạn context/token. Hãy giảm độ dài đoạn.")
        return clean_translation(str(data.get("content", "")))

    def complete(self, prompt: str, max_tokens: int | None = None) -> str:
        try:
            return self._complete_once(prompt, max_tokens)
        except requests.RequestException as exc:
            status = exc.response.status_code if exc.response is not None else 0
            if 400 <= status < 500:
                raise
            self.log(f"Máy chủ dịch bị gián đoạn ({exc}). Đang tự khởi động lại...")
            self.stop()
            self.start()
            return self._complete_once(prompt, max_tokens)


MARKER_RE = re.compile(r"<<<SEG_(\d{6})>>>")


def clean_translation(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^Vietnamese\s*:\s*", "", text, flags=re.IGNORECASE)
    return text.strip()


def build_batch_prompt(items: list[tuple[int, str]], source_language: str = "Chinese (Simplified)") -> str:
    body = "\n".join(f"<<<SEG_{seq:06d}>>>\n{text}" for seq, text in items)
    return (
        f"Translate this from {source_language} to Vietnamese:\n"
        "Keep every marker in the form <<<SEG_000000>>> exactly unchanged and translate all text after each marker. "
        "Do not explain, summarize, add or omit content.\n"
        f"{source_language}:\n{body}\nVietnamese:\n"
    )


def parse_batch(text: str, expected: list[int]) -> dict[int, str]:
    matches = list(MARKER_RE.finditer(text))
    result: dict[int, str] = {}
    for i, match in enumerate(matches):
        seq = int(match.group(1))
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        result[seq] = text[start:end].strip()
    if any(seq not in result or not result[seq] for seq in expected):
        return {}
    return result


def build_single_prompt(text: str, source_language: str = "Chinese (Simplified)") -> str:
    return (
        f"Translate this from {source_language} to Vietnamese:\n"
        f"{source_language}: {text}\n"
        "Vietnamese:"
    )
