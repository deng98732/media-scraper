#!/home/deng1/.hermes/hermes-agent/venv/bin/python
"""全自动采集引擎 — 按配置自动采集音频/视频/图片，支持去重和定时调度。

Usage:
    from auto_engine import AutoScraper
    scraper = AutoScraper("config.yaml")
    scraper.run_all()
"""

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import yaml
import yt_dlp

logger = logging.getLogger("auto-scraper")

# ============================================================
# 配置加载
# ============================================================

class AutoScraper:
    def __init__(self, config_path: str = "config.yaml"):
        self.config_path = Path(config_path)
        self.config = self._load_config()
        self.base_dir = self._resolve_output_dir()
        self.dedup_db = self.base_dir / self.config["global"].get("dedup_db", "download_history.json")
        self.history: dict[str, dict] = self._load_history()
        self.stats = {"music": 0, "video": 0, "image": 0, "skipped": 0, "errors": 0}
        self.start_time = datetime.now(timezone.utc)

    def _load_config(self) -> dict:
        with open(self.config_path, encoding="utf-8") as f:
            return yaml.safe_load(f)

    def _resolve_output_dir(self) -> Path:
        """解析输出目录 — D盘 → WSL /mnt/d/，不存在则回退 ~/Downloads"""
        raw = self.config["global"]["output_base"]
        # D:/path → /mnt/d/path (WSL)
        if raw.startswith("D:") or raw.startswith("d:"):
            wsl_path = Path("/mnt/d") / raw[3:].lstrip("/\\")
            if wsl_path.parent.exists():
                wsl_path.mkdir(parents=True, exist_ok=True)
                return wsl_path
        # 直接路径
        p = Path(raw)
        if p.parent.exists() or str(p).startswith("/"):
            p.mkdir(parents=True, exist_ok=True)
            return p
        # 回退
        fallback = Path.home() / "Downloads" / "media-scraper"
        fallback.mkdir(parents=True, exist_ok=True)
        logger.warning(f"D盘不可用，回退到: {fallback}")
        return fallback

    def _load_history(self) -> dict:
        if self.dedup_db.exists():
            try:
                return json.loads(self.dedup_db.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_history(self):
        self.dedup_db.parent.mkdir(parents=True, exist_ok=True)
        self.dedup_db.write_text(json.dumps(self.history, ensure_ascii=False, indent=2), encoding="utf-8")

    def _is_duplicate(self, source_name: str, video_id: str) -> bool:
        key = f"{source_name}:{video_id}"
        if key in self.history:
            # 检查文件是否还存在
            path = self.history[key].get("path", "")
            if path and Path(path).exists():
                return True
        return False

    def _mark_downloaded(self, source_name: str, video_id: str, path: str, title: str, media_type: str):
        key = f"{source_name}:{video_id}"
        self.history[key] = {
            "path": str(path),
            "title": title,
            "type": media_type,
            "date": datetime.now(timezone.utc).isoformat(),
        }

    def _cache_dir(self) -> str:
        return os.path.join(tempfile.gettempdir(), f"ytdl_auto_{uuid.uuid4().hex[:8]}")

    def _apply_proxy(self, opts: dict):
        """如果配置了代理，应用到 yt-dlp opts"""
        if self.config["global"].get("proxy_enabled"):
            proxy = self.config["global"].get("proxy", "")
            if proxy:
                opts["proxy"] = proxy
                opts["nocheckcertificate"] = True  # 代理 SSL 兼容

    # ============================================================
    # 🎵 音乐采集
    # ============================================================
    def scrape_music(self) -> int:
        if not self.config.get("music", {}).get("enabled"):
            logger.info("⏭️  音乐采集已禁用")
            return 0

        music_cfg = self.config["music"]
        output_dir = self.base_dir / music_cfg["output_dir"]
        count = 0
        max_per = self.config["global"]["max_per_source"]
        max_dur = self.config["global"]["max_duration_seconds"]

        for source in music_cfg.get("sources", []):
            name = source["name"]
            url = source["url"]
            keywords = source.get("filter_keywords", [])
            logger.info(f"🎵 [{name}] 采集音乐...")

            try:
                entries = self._extract_entries(url, max_per * 2)
                downloaded = 0
                for entry in entries:
                    if downloaded >= max_per:
                        break
                    vid = entry.get("id", "")
                    if self._is_duplicate(name, vid):
                        logger.debug(f"  ⏭️  跳过已下载: {entry.get('title','')[:50]}")
                        self.stats["skipped"] += 1
                        continue

                    # 过滤时长
                    duration = entry.get("duration") or 0
                    if duration > max_dur:
                        logger.debug(f"  ⏭️  时长过长 ({duration}s): {entry.get('title','')[:50]}")
                        continue

                    # 关键词过滤
                    title = (entry.get("title") or "").lower()
                    if keywords and not any(kw.lower() in title for kw in keywords):
                        continue

                    # 下载
                    entry_url = entry.get("webpage_url") or entry.get("url") or f"https://youtube.com/watch?v={vid}"
                    result = self._download_audio(entry_url, output_dir / name, music_cfg)
                    if result["status"] == "completed":
                        self._mark_downloaded(name, vid, result["path"], result["title"], "music")
                        downloaded += 1
                        count += 1
                        self.stats["music"] += 1
                        logger.info(f"  ✅ {result['title'][:60]}")
                    else:
                        self.stats["errors"] += 1
                        logger.warning(f"  ❌ 下载失败: {result.get('error','?')}")

                logger.info(f"  📊 {name}: {downloaded}/{len(entries)} 首新曲")
            except Exception as e:
                logger.error(f"  ❌ [{name}] 采集失败: {e}")
                self.stats["errors"] += 1

        return count

    # ============================================================
    # 🎬 视频采集
    # ============================================================
    def scrape_video(self) -> int:
        if not self.config.get("video", {}).get("enabled"):
            logger.info("⏭️  视频采集已禁用")
            return 0

        video_cfg = self.config["video"]
        output_dir = self.base_dir / video_cfg["output_dir"]
        count = 0
        max_per = self.config["global"]["max_per_source"]
        clip_sec = self.config["global"]["video_clip_seconds"]
        clip_mode = video_cfg.get("clip_mode", True)

        for source in video_cfg.get("sources", []):
            name = source["name"]
            url = source["url"]
            keywords = source.get("filter_keywords", [])
            logger.info(f"🎬 [{name}] 采集视频素材...")

            try:
                entries = self._extract_entries(url, max_per * 2)
                downloaded = 0
                for entry in entries:
                    if downloaded >= max_per:
                        break
                    vid = entry.get("id", "")
                    if self._is_duplicate(name, vid):
                        self.stats["skipped"] += 1
                        continue

                    duration = entry.get("duration") or 0
                    title = (entry.get("title") or "").lower()
                    if keywords and not any(kw.lower() in title for kw in keywords):
                        continue

                    # 跳过超长视频（>30分钟）
                    if duration > 1800:
                        continue
                    # 跳过超预估大小的视频 (>200MB 估算)
                    filesize = entry.get("filesize") or entry.get("filesize_approx") or 0
                    if filesize > 200 * 1024 * 1024:
                        logger.debug(f"  ⏭️  文件过大 ({filesize//1024//1024}MB): {title[:40]}")
                        continue

                    entry_url = entry.get("webpage_url") or entry.get("url") or f"https://youtube.com/watch?v={vid}"
                    result = self._download_video(entry_url, output_dir / name, video_cfg,
                                                   clip_seconds=clip_sec if clip_mode else 0)
                    if result["status"] == "completed":
                        self._mark_downloaded(name, vid, result["path"], result["title"], "video")
                        downloaded += 1
                        count += 1
                        self.stats["video"] += 1
                        logger.info(f"  ✅ {result['title'][:60]}")
                    else:
                        self.stats["errors"] += 1
                        logger.warning(f"  ❌ 下载失败: {result.get('error','?')}")

                logger.info(f"  📊 {name}: {downloaded} 个新素材")
            except Exception as e:
                logger.error(f"  ❌ [{name}] 采集失败: {e}")
                self.stats["errors"] += 1

        return count

    # ============================================================
    # 🖼️ 图片采集
    # ============================================================
    def scrape_images(self) -> int:
        if not self.config.get("image", {}).get("enabled"):
            logger.info("⏭️  图片采集已禁用")
            return 0

        image_cfg = self.config["image"]
        count = 0

        # Pinterest boards
        pinterest = image_cfg.get("pinterest", {})
        if pinterest.get("enabled"):
            for board in pinterest.get("boards", []):
                name = board["name"]
                url = board["url"]
                max_count = board.get("count", 20)
                output_dir = self.base_dir / image_cfg["output_dir"] / "pinterest" / name
                logger.info(f"🖼️  [Pinterest/{name}] 采集图片 (最多 {max_count} 张)...")

                try:
                    result = self._download_images(url, output_dir, max_count)
                    if result["status"] == "completed":
                        count += result.get("count", 0)
                        self.stats["image"] += result.get("count", 0)
                        logger.info(f"  ✅ {name}: {result.get('count',0)} 张")
                    else:
                        self.stats["errors"] += 1
                        logger.warning(f"  ❌ {name}: {result.get('error','?')}")
                except Exception as e:
                    logger.error(f"  ❌ [{name}] 采集失败: {e}")
                    self.stats["errors"] += 1

        return count

    # ============================================================
    # 核心下载方法
    # ============================================================
    def _extract_entries(self, url: str, max_results: int) -> list[dict]:
        """从频道/搜索URL提取视频列表"""
        is_bilibili = "bilibili" in url.lower() or url.startswith("bilisearch")

        opts = {
            "quiet": True, "no_warnings": True,
            "playlistend": max_results,
            "cachedir": self._cache_dir(),
            "no_check_certificate": True,
        }

        # B站不要 flat (会412)，其他平台用 flat 加速
        if not is_bilibili:
            opts["extract_flat"] = True
        else:
            opts["http_headers"] = {
                "Referer": "https://www.bilibili.com/",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            }

        self._apply_proxy(opts)

        # bilisearch:N:query → B站搜索
        if url.startswith("bilisearch"):
            match = re.match(r"bilisearch(\d+):(.+)", url)
            if match:
                count, query = match.groups()
                opts["default_search"] = "bilisearch"
                url = f"bilisearch{count}:{query}"

        # ytsearch:N:query → YouTube搜索
        elif url.startswith("ytsearch"):
            match = re.match(r"ytsearch(\d+):(.+)", url)
            if match:
                count, query = match.groups()
                opts["default_search"] = "ytsearch"
                url = f"ytsearch{count}:{query}"

        else:
            opts["playlist_items"] = f"1-{max_results}"

        with yt_dlp.YoutubeDL(opts) as ydl:
            try:
                info = ydl.extract_info(url, download=False)
                entries = info.get("entries") or []
                return [e for e in entries if e]
            except Exception as e:
                logger.error(f"  提取列表失败: {e}")
                return []

    def _download_audio(self, url: str, output_dir: Path, cfg: dict) -> dict:
        """下载音频并转码为 MP3"""
        output_dir.mkdir(parents=True, exist_ok=True)

        opts = {
            "outtmpl": str(output_dir / "%(title).120s.%(ext)s"),
            "format": cfg.get("format", "bestaudio/best"),
            "quiet": True, "no_warnings": True,
            "retries": 3, "fragment_retries": 3,
            "cachedir": self._cache_dir(),
            "ffmpeg_location": shutil.which("ffmpeg") or "/usr/bin/ffmpeg",
            "no_check_certificate": True,
            # B站必须 headers
            "http_headers": {
                "Referer": "https://www.bilibili.com/",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            },
        }

        # 音频后处理 → MP3
        postprocess = cfg.get("postprocess", [])
        if postprocess:
            opts["postprocessors"] = postprocess
        self._apply_proxy(opts)

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                result = ydl.extract_info(url, download=True)
            path = ydl.prepare_filename(result)
            # 如果转码了 mp3，路径改为 mp3
            if postprocess:
                path = str(Path(path).with_suffix(".mp3"))
            size = os.path.getsize(path) if os.path.exists(path) else 0
            return {
                "status": "completed", "path": path,
                "title": result.get("title", ""),
                "size": size,
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}

    def _download_video(self, url: str, output_dir: Path, cfg: dict, clip_seconds: int = 0) -> dict:
        """下载视频，可选截取前N秒"""
        output_dir.mkdir(parents=True, exist_ok=True)

        opts = {
            "outtmpl": str(output_dir / "%(title).120s.%(ext)s"),
            "format": cfg.get("format", "best[height<=1080]/best"),
            "merge_output_format": "mp4",
            "quiet": True, "no_warnings": True,
            "retries": 3, "fragment_retries": 3,
            "cachedir": self._cache_dir(),
            "ffmpeg_location": shutil.which("ffmpeg") or "/usr/bin/ffmpeg",
            "no_check_certificate": True,
            "http_headers": {
                "Referer": "https://www.bilibili.com/",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            },
            "max_filesize": 150 * 1024 * 1024,  # 硬限制150MB
        }
        self._apply_proxy(opts)

        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                result = ydl.extract_info(url, download=True)
            path = ydl.prepare_filename(result)

            # 截取前N秒
            if clip_seconds > 0:
                path = self._clip_video(path, clip_seconds)

            size = os.path.getsize(path) if os.path.exists(path) else 0
            return {
                "status": "completed", "path": path,
                "title": result.get("title", ""),
                "size": size,
            }
        except Exception as e:
            return {"status": "error", "error": str(e)}

    def _clip_video(self, input_path: str, duration: int) -> str:
        """用 ffmpeg 截取视频前N秒"""
        output_path = str(Path(input_path).with_stem(Path(input_path).stem + f"_clip{duration}s"))
        cmd = [
            shutil.which("ffmpeg") or "ffmpeg",
            "-y", "-i", input_path,
            "-t", str(duration),
            "-c", "copy",
            "-avoid_negative_ts", "make_zero",
            output_path,
        ]
        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=120)
            # 如果成功，替换原文件
            os.replace(output_path, input_path)
            return input_path
        except Exception as e:
            logger.warning(f"  视频截取失败 (保留原文件): {e}")
            return input_path

    def _download_images(self, url: str, output_dir: Path, max_count: int) -> dict:
        """用 gallery-dl 下载图片"""
        output_dir.mkdir(parents=True, exist_ok=True)
        gallery_dl = shutil.which("gallery-dl")

        if not gallery_dl:
            logger.warning("gallery-dl 未安装，跳过图片采集")
            return {"status": "error", "error": "gallery-dl not found"}

        cmd = [
            gallery_dl,
            "--dest", str(output_dir),
            "--range", f"1-{max_count}",
            "--no-part",
        ]
        # 代理
        if self.config["global"].get("proxy_enabled"):
            proxy = self.config["global"].get("proxy", "")
            if proxy:
                cmd.extend(["--proxy", proxy])
        cmd.append(url)

        try:
            subprocess.run(cmd, check=True, capture_output=True, timeout=300, text=True)
            files = list(output_dir.rglob("*"))
            count = len([f for f in files if f.is_file() and f.suffix.lower() in
                         (".jpg", ".jpeg", ".png", ".webp", ".gif")])
            return {"status": "completed", "count": count}
        except Exception as e:
            return {"status": "error", "error": str(e)}

    # ============================================================
    # 运行入口
    # ============================================================
    def run_all(self) -> dict:
        """执行全部采集"""
        logger.info("=" * 60)
        logger.info("🚀 全自动媒体采集启动")
        logger.info(f"📁 输出目录: {self.base_dir}")
        logger.info(f"🕐 开始时间: {self.start_time.isoformat()}")
        logger.info("=" * 60)

        # 1. 音乐
        logger.info("\n🎵 === 音乐采集 ===")
        music_count = self.scrape_music()
        logger.info(f"🎵 音乐: {music_count} 首新曲\n")

        # 2. 视频
        logger.info("🎬 === 视频素材采集 ===")
        video_count = self.scrape_video()
        logger.info(f"🎬 视频: {video_count} 个新素材\n")

        # 3. 图片
        logger.info("🖼️ === 图片采集 ===")
        image_count = self.scrape_images()
        logger.info(f"🖼️ 图片: {image_count} 张新图\n")

        # 保存历史
        self._save_history()

        # 汇总
        elapsed = (datetime.now(timezone.utc) - self.start_time).total_seconds()
        summary = {
            "music_new": self.stats["music"],
            "video_new": self.stats["video"],
            "image_new": self.stats["image"],
            "skipped": self.stats["skipped"],
            "errors": self.stats["errors"],
            "elapsed_seconds": round(elapsed, 1),
            "output_dir": str(self.base_dir),
        }

        logger.info("=" * 60)
        logger.info(f"📊 采集完成！用时 {elapsed:.0f}s")
        logger.info(f"  🎵 新音乐: {summary['music_new']} 首")
        logger.info(f"  🎬 新视频: {summary['video_new']} 个")
        logger.info(f"  🖼️ 新图片: {summary['image_new']} 张")
        logger.info(f"  ⏭️  跳过: {summary['skipped']}")
        logger.info(f"  ❌ 错误: {summary['errors']}")
        logger.info(f"  📁 目录: {summary['output_dir']}")
        logger.info("=" * 60)

        return summary


# ============================================================
# CLI
# ============================================================
if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )

    config = sys.argv[1] if len(sys.argv) > 1 else "config.yaml"
    scraper = AutoScraper(config)
    scraper.run_all()
