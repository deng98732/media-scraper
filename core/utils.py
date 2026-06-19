#!/home/deng1/.hermes/hermes-agent/venv/bin/python
"""Shared utilities for platform detection, path handling, and filename sanitization."""

import os
import re
import random
from pathlib import Path
from urllib.parse import urlparse

PLATFORM_PATTERNS = {
    "youtube": ["youtube.com", "youtu.be", "m.youtube.com"],
    "bilibili": ["bilibili.com", "b23.tv"],
    "tiktok": ["tiktok.com", "vm.tiktok.com"],
    "instagram": ["instagram.com", "instagr.am"],
    "twitter": ["twitter.com", "x.com", "t.co"],
    "douyin": ["douyin.com"],
    "pinterest": ["pinterest.com", "pin.it"],
    "pixiv": ["pixiv.net"],
}

VIDEO_PLATFORMS = {"youtube", "bilibili", "tiktok", "instagram", "twitter", "douyin"}
IMAGE_PLATFORMS = {"pinterest", "instagram", "twitter", "pixiv"}
MUSIC_PLATFORMS = set()

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_1) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:133.0) Gecko/20100101 Firefox/133.0",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Edge/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_1) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Mobile/15E148 Safari/604.1",
]


def get_random_ua() -> str:
    return random.choice(USER_AGENTS)


def detect_platform(url: str) -> str | None:
    parsed = urlparse(url)
    hostname = parsed.hostname or ""
    for platform, patterns in PLATFORM_PATTERNS.items():
        for p in patterns:
            if p in hostname:
                return platform
    return None


def detect_type(url: str) -> str:
    platform = detect_platform(url)
    if platform is None:
        return "unknown"
    if platform in VIDEO_PLATFORMS and platform in IMAGE_PLATFORMS:
        if "instagram" in url or "twitter" in url or "x.com" in url:
            if "/p/" in url or "/reel/" in url or "/tv/" in url:
                return "image"
            return "video"
        return "video"
    if platform in VIDEO_PLATFORMS:
        return "video"
    if platform in IMAGE_PLATFORMS:
        return "image"
    if platform in MUSIC_PLATFORMS:
        return "music"
    return "unknown"


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def format_size(size_bytes: int | float) -> str:
    if size_bytes is None:
        return "unknown"
    size_bytes = int(size_bytes)
    if size_bytes < 0:
        return "0 B"
    units = [("B", 0), ("KB", 1), ("MB", 2), ("GB", 3), ("TB", 4)]
    for unit, exp in reversed(units):
        if size_bytes >= 1024**exp:
            val = size_bytes / (1024**exp)
            return f"{val:.2f} {unit}"
    return f"{size_bytes} B"


def sanitize_filename(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        return "untitled"
    if len(name) > 200:
        name = name[:200]
    return name


def get_base_dir() -> Path:
    """获取默认输出目录 — 优先 D 盘，其次 ~/Downloads"""
    d_drive = Path("/mnt/d/media-scraper")
    if d_drive.parent.exists():
        return d_drive
    return Path.home() / "Downloads" / "media-scraper"
