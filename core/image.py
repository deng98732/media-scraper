#!/home/deng1/.hermes/hermes-agent/venv/bin/python
"""Image download engine wrapping gallery-dl with platform detection and progress reporting."""

import json
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Optional

from core.utils import (
    detect_platform,
    ensure_dir,
    format_size,
    get_base_dir,
    get_random_ua,
    sanitize_filename,
)

logger = logging.getLogger(__name__)

PLATFORM_OUTPUT_TEMPLATES = {
    "pinterest": "{board}/{title}_{num}.{extension}",
    "pixiv": "{user_id}/{title}_{num}.{extension}",
    "instagram": "{user}/{title}_{num}.{extension}",
    "twitter": "{user}_{category}/{title}_{num}.{extension}",
}


class ImageEngine:
    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = output_dir or (get_base_dir() / "image")

    def get_info(self, url: str) -> dict[str, Any]:
        platform = detect_platform(url) or "unknown"
        result = subprocess.run(
            ["gallery-dl", "--dump-json", "--range", "1-5", "--no-download", url],
            capture_output=True,
            text=True,
            timeout=60,
        )

        previews = []
        count = 0
        total_count = None

        if result.returncode == 0:
            for line in result.stdout.strip().split("\n"):
                line = line.strip()
                if not line:
                    continue
                try:
                    meta = json.loads(line)
                    count += 1
                    url_val = meta.get("url", "")
                    filename = meta.get("filename", "")
                    previews.append({
                        "url": url_val,
                        "filename": filename,
                        "num": meta.get("num", count),
                        "category": meta.get("category", ""),
                    })
                    if total_count is None:
                        total_count = meta.get("count")
                except json.JSONDecodeError:
                    continue
        else:
            logger.warning("gallery-dl get_info failed for %s: %s", url, result.stderr[:200])

        return {
            "platform": platform,
            "count": total_count or count,
            "previews": previews,
            "sample_count": count,
        }

    def download(
        self,
        url: str,
        output_dir: Optional[Path] = None,
        progress_callback: Optional[Callable[[dict], None]] = None,
    ) -> dict[str, Any]:
        target_dir = output_dir or self.output_dir
        platform = detect_platform(url) or "unknown"
        ensure_dir(target_dir)

        template = PLATFORM_OUTPUT_TEMPLATES.get(platform, "{category}/{user}/{title}_{num}.{extension}")
        outpath = str(target_dir / template)

        ua = get_random_ua()
        cmd = [
            "gallery-dl",
            "--no-clean-directories",
            "--no-mtime",
            "--user-agent", ua,
            "--retries", "5",
            "--sleep-request", "0-3",
            "-d", outpath,
            url,
        ]

        if progress_callback:
            progress_callback({
                "status": "starting",
                "platform": platform,
            })

        try:
            process = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=600,
            )

            downloaded_files = []
            total_size = 0

            if process.returncode == 0:
                for root, _dirs, files in os.walk(target_dir / platform):
                    for f in files:
                        fpath = os.path.join(root, f)
                        fsize = os.path.getsize(fpath)
                        total_size += fsize
                        downloaded_files.append({
                            "path": fpath,
                            "filename": f,
                            "size": fsize,
                            "size_str": format_size(fsize),
                        })

                if progress_callback:
                    progress_callback({
                        "status": "completed",
                        "count": len(downloaded_files),
                        "total_size": total_size,
                        "total_size_str": format_size(total_size),
                    })

                return {
                    "status": "completed",
                    "count": len(downloaded_files),
                    "files": downloaded_files,
                    "total_size": total_size,
                    "total_size_str": format_size(total_size),
                    "platform": platform,
                }
            else:
                error_msg = process.stderr.strip()[:300] if process.stderr else "gallery-dl exited with error"
                logger.error("gallery-dl download failed: %s", error_msg)
                if progress_callback:
                    progress_callback({
                        "status": "error",
                        "error": error_msg,
                    })
                return {
                    "status": "error",
                    "error": error_msg,
                    "platform": platform,
                }

        except subprocess.TimeoutExpired:
            msg = "gallery-dl timed out after 10 minutes"
            if progress_callback:
                progress_callback({"status": "error", "error": msg})
            return {"status": "error", "error": msg, "platform": platform}
        except FileNotFoundError:
            msg = "gallery-dl not found. Install with: pip install gallery-dl"
            if progress_callback:
                progress_callback({"status": "error", "error": msg})
            return {"status": "error", "error": msg, "platform": platform}
