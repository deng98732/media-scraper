# Media Scraper — Implementation Plan

## Project: /home/deng1/projects/media-scraper/
Python venv: /home/deng1/.hermes/hermes-agent/venv/bin/python (yt-dlp, gallery-dl, aiohttp all installed)

## Phase 1: Core Engine

### 1. core/engine.py — Video download engine
- Wrap yt-dlp in a clean class `VideoEngine`
- Methods: `get_info(url)` → {title, duration, formats, thumbnail}, `download(url, format_id, output_dir)` 
- Progress callback via yt-dlp's `progress_hooks`
- Auto-resume (skip existing files)
- Supported: YouTube, Bilibili, TikTok, Instagram, Twitter/X, Douyin
- Bilibili: auto-detect BV/av号, support subtitle download
- Output path: ~/Downloads/media-scraper/video/{platform}/{title}.{ext}

### 2. core/image.py — Image download engine  
- Wrap gallery-dl in `ImageEngine`
- Methods: `get_info(url)` → {count, previews}, `download(url, output_dir)`
- Supported: Pinterest, Instagram, Twitter/X, Pixiv
- Output path: ~/Downloads/media-scraper/image/{platform}/{board|user}/

### 3. core/utils.py — Shared utilities
- `detect_platform(url)` → platform name
- `detect_type(url)` → "video" | "image" | "music" | "unknown"
- `ensure_dir(path)`, `format_size(bytes)`, `sanitize_filename(name)`
- Random user-agent rotation list

## Phase 2: Web Server

### 4. server.py — aiohttp backend
- Static file serving (index.html, CSS, JS)
- POST /api/info — takes {url}, returns {platform, type, title, formats, thumbnail}
- POST /api/download — takes {url, format_id}, returns streaming progress, saves to disk
- POST /api/batch — takes {urls: [...]}, queues downloads
- GET /api/history — list downloaded files
- SSE progress streaming for real-time updates

### 5. index.html — Web UI
- Dark anime theme (暗色动漫风, matching user preference)
- Layout: sidebar (input) + main (results/preview)
- URL input with paste support + auto-detect button
- Platform badge auto-detection (B站/YouTube/TikTok/etc icons)
- Format/quality selector (radio buttons with file size)
- Download button with progress bar
- Batch mode: paste multiple URLs (one per line)
- History panel: past downloads with file size, date, platform icon
- Responsive design

## Phase 3: CLI

### 6. cli.py
- click-based CLI
- Commands: video, image, batch
- --quality, --output, --subtitle flags
- Progress bars with rich
- `python cli.py "url"` auto-detects type

## Implementation Order
Do NOT skip steps. Build sequentially:
1. core/utils.py (no deps)
2. core/engine.py (depends on utils)
3. core/image.py (depends on utils)  
4. server.py (depends on core/)
5. index.html (standalone, but must work with server.py API)
6. cli.py (depends on core/)

For each file: write complete, production-quality code. No stubs, no TODOs, no placeholders.
