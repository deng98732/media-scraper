#!/home/deng1/.hermes/hermes-agent/venv/bin/python
"""Video download engine — yt-dlp wrapper with platform detection + ffmpeg merge."""

import logging
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable, Optional

import yt_dlp

from core.utils import (
    detect_platform, ensure_dir, format_size,
    get_base_dir, get_random_ua, sanitize_filename,
)

logger = logging.getLogger(__name__)


class VideoEngine:
    def __init__(self, output_dir: Optional[Path] = None):
        self.output_dir = output_dir or (get_base_dir() / "video")

    def get_info(self, url: str) -> dict[str, Any]:
        opts = {
            "quiet": True, "no_warnings": True,
            "user_agent": get_random_ua(),
            "socket_timeout": 30, "retries": 3,
            "no_color": True, "ignore_no_formats_error": True,
            "cachedir": self._cache_dir(),
        }
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)

        return self._parse_info(info, url)

    def download(
        self, url: str, format_id: Optional[str] = None,
        output_dir: Optional[Path] = None,
        progress_callback: Optional[Callable[[dict], None]] = None,
        download_subtitles: bool = False,
    ) -> dict[str, Any]:
        target_dir = output_dir or self.output_dir
        platform = detect_platform(url) or "unknown"

        progress_hook = None
        if progress_callback:
            def _hook(d):
                if d["status"] == "downloading":
                    progress_callback({
                        "status": "downloading",
                        "downloaded_bytes": d.get("downloaded_bytes", 0),
                        "total_bytes": d.get("total_bytes") or d.get("total_bytes_estimate", 0),
                        "speed": d.get("speed", 0),
                        "eta": d.get("eta", 0),
                    })
                elif d["status"] == "finished":
                    progress_callback({"status": "finished", "filename": d.get("filename", "")})
            progress_hook = [_hook]

        opts = {
            "outtmpl": str(target_dir / platform / "%(title)s.%(ext)s"),
            "format": format_id or "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best",
            "merge_output_format": "mp4",
            "quiet": True, "no_warnings": True,
            "user_agent": get_random_ua(),
            "retries": 5, "fragment_retries": 5,
            "no_color": True,
            "ffmpeg_location": "/usr/bin/ffmpeg",
            "cachedir": self._cache_dir(),
        }
        if download_subtitles or platform == "bilibili":
            opts.update(writesubtitles=True, writeautomaticsub=True,
                        subtitleslangs=["en", "zh-Hans", "zh-Hant", "zh", "ja"],
                        subtitlesformat="srt")
        if progress_hook:
            opts["progress_hooks"] = progress_hook

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                result = ydl.extract_info(url, download=True)
            path = ydl.prepare_filename(result)
            size = os.path.getsize(path) if os.path.exists(path) else 0
            return {
                "status": "completed", "path": path,
                "filename": os.path.basename(path),
                "size": size, "size_str": format_size(size),
                "title": sanitize_filename(result.get("title", "")),
                "platform": platform,
            }
        except Exception as e:
            logger.exception("Download failed")
            return {"status": "error", "error": str(e), "platform": platform}

    def _cache_dir(self) -> str:
        return os.path.join(tempfile.gettempdir(), f"ytdl_{uuid.uuid4().hex[:8]}")

    def _parse_info(self, info: dict, url: str) -> dict:
        platform = detect_platform(url) or "unknown"
        formats = []
        for f in info.get("formats", []):
            vcodec, acodec = f.get("vcodec", "none"), f.get("acodec", "none")
            filesize = f.get("filesize") or f.get("filesize_approx")
            resolution = f.get("resolution", f.get("format_note", "audio"))
            fps = f.get("fps")

            if vcodec == "none" and acodec != "none":
                label, ftype = f"🔊 纯音频 ({f.get('ext','?')})", "audio"
            elif vcodec != "none" and acodec == "none":
                label, ftype = f"🎞️ 纯画面 ({f.get('ext','?')})", "video"
            elif vcodec != "none" and acodec != "none":
                label, ftype = f"🎬 {resolution} {f.get('ext','?')}", "merged"
            else:
                label, ftype = f.get('ext', '?'), "unknown"
            if fps and ftype != "audio":
                label = f"{label} {fps}fps"

            formats.append({
                "format_id": f.get("format_id", ""), "ext": f.get("ext", ""),
                "resolution": label, "filesize": filesize,
                "filesize_str": format_size(filesize) if filesize else "unknown",
                "vcodec": vcodec, "acodec": acodec,
                "type": ftype,
            })

        return {
            "platform": platform,
            "title": sanitize_filename(info.get("title", "")),
            "duration": info.get("duration", 0),
            "thumbnail": info.get("thumbnail", ""),
            "uploader": info.get("uploader", ""),
            "description": (info.get("description") or "")[:500],
            "view_count": info.get("view_count"),
            "formats": formats,
            "webpage_url": info.get("webpage_url", url),
            "id": info.get("id", ""),
        }
