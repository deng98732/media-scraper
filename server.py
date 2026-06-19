#!/home/deng1/.hermes/hermes-agent/venv/bin/python
"""aiohttp web server for media scraper with REST API and SSE progress streaming."""

import asyncio
import json
import logging
import os
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import aiohttp_cors
from aiohttp import web

from core.engine import VideoEngine
from core.image import ImageEngine
from core.utils import detect_platform, detect_type, ensure_dir, format_size, get_base_dir

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

BASE_DIR = get_base_dir()
HISTORY_FILE = BASE_DIR / "history.json"
history_lock = asyncio.Lock()

download_queues: dict[str, asyncio.Queue] = defaultdict(asyncio.Queue)
sse_clients: list[web.StreamResponse] = []


def _load_history() -> list[dict]:
    try:
        if HISTORY_FILE.exists():
            with open(HISTORY_FILE, "r") as f:
                return json.load(f)
    except (json.JSONDecodeError, OSError):
        pass
    return []


def _save_history(history: list[dict]):
    ensure_dir(HISTORY_FILE.parent)
    with open(HISTORY_FILE, "w") as f:
        json.dump(history, f, indent=2, ensure_ascii=False)


async def _add_to_history(entry: dict):
    async with history_lock:
        history = _load_history()
        history.insert(0, entry)
        history = history[:500]
        _save_history(history)
        await _broadcast({"type": "history_updated"})


async def _broadcast(data: dict):
    msg = f"data: {json.dumps(data)}\n\n"
    dead = []
    for client in sse_clients:
        try:
            await client.write(msg.encode("utf-8"))
        except Exception:
            dead.append(client)
    for c in dead:
        if c in sse_clients:
            sse_clients.remove(c)


async def handle_info(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        url = body.get("url", "").strip()
        if not url:
            return web.json_response({"error": "URL is required"}, status=400)

        media_type = detect_type(url)
        platform = detect_platform(url) or "unknown"

        if media_type == "video":
            engine = VideoEngine()
            info = engine.get_info(url)
            return web.json_response(info)
        elif media_type == "image":
            engine = ImageEngine()
            info = engine.get_info(url)
            return web.json_response(info)
        else:
            return web.json_response(
                {"error": f"Unsupported URL type: {media_type}", "platform": platform, "type": media_type},
                status=400,
            )

    except Exception as e:
        logger.exception("Error getting info")
        return web.json_response({"error": str(e)}, status=500)


async def handle_download(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        url = body.get("url", "").strip()
        format_id = body.get("format_id")
        # "auto" → 交给引擎自动合并画面+音频
        if format_id == "auto":
            format_id = None
        download_subtitles = body.get("subtitles", False)

        if not url:
            return web.json_response({"error": "URL is required"}, status=400)

        media_type = detect_type(url)

        progress_updates = []

        def on_progress(data: dict):
            progress_updates.append(data)

        if media_type == "video":
            engine = VideoEngine()
            result = engine.download(
                url,
                format_id=format_id,
                progress_callback=on_progress,
                download_subtitles=download_subtitles,
            )

            for update in progress_updates:
                await _broadcast({"type": "download_progress", "data": update})

            entry = {
                "type": "video",
                "url": url,
                "title": result.get("title", ""),
                "path": result.get("path", ""),
                "filename": result.get("filename", ""),
                "size": result.get("size", 0),
                "size_str": result.get("size_str", ""),
                "platform": result.get("platform", "unknown"),
                "timestamp": time.time(),
                "status": result.get("status", "completed"),
            }
            await _add_to_history(entry)
            return web.json_response(result)

        elif media_type == "image":
            engine = ImageEngine()
            result = engine.download(url, progress_callback=on_progress)

            for update in progress_updates:
                await _broadcast({"type": "download_progress", "data": update})

            entry = {
                "type": "image",
                "url": url,
                "title": f"Image batch from {result.get('platform', 'unknown')}",
                "path": str(BASE_DIR / "image"),
                "filename": f"{result.get('count', 0)} files",
                "size": result.get("total_size", 0),
                "size_str": result.get("total_size_str", ""),
                "platform": result.get("platform", "unknown"),
                "timestamp": time.time(),
                "status": result.get("status", "completed"),
            }
            await _add_to_history(entry)
            return web.json_response(result)
        else:
            return web.json_response({"error": f"Unsupported type: {media_type}"}, status=400)

    except Exception as e:
        logger.exception("Error downloading")
        return web.json_response({"error": str(e)}, status=500)


async def handle_batch(request: web.Request) -> web.Response:
    try:
        body = await request.json()
        urls = body.get("urls", [])
        if not urls:
            return web.json_response({"error": "No URLs provided"}, status=400)

        results = []
        for url in urls:
            url = url.strip()
            if not url:
                continue
            try:
                media_type = detect_type(url)
                if media_type == "video":
                    engine = VideoEngine()
                    result = engine.download(url)
                elif media_type == "image":
                    engine = ImageEngine()
                    result = engine.download(url)
                else:
                    result = {"status": "skipped", "url": url, "error": "unsupported"}

                await _add_to_history({
                    "type": media_type,
                    "url": url,
                    "title": result.get("title", result.get("filename", url)),
                    "platform": detect_platform(url) or "unknown",
                    "size": result.get("size") or result.get("total_size", 0),
                    "size_str": result.get("size_str") or result.get("total_size_str", ""),
                    "timestamp": time.time(),
                    "status": result.get("status", "completed"),
                })
                results.append({"url": url, "status": result.get("status"), "detail": result})
            except Exception as e:
                results.append({"url": url, "status": "error", "error": str(e)})
                logger.exception("Batch download failed for %s", url)

        return web.json_response({"results": results, "total": len(results)})

    except Exception as e:
        logger.exception("Batch download error")
        return web.json_response({"error": str(e)}, status=500)


async def handle_history(request: web.Request) -> web.Response:
    history = _load_history()
    return web.json_response({"history": history, "total": len(history)})


async def handle_sse(request: web.Request) -> web.StreamResponse:
    response = web.StreamResponse(
        headers={
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }
    )
    await response.prepare(request)
    sse_clients.append(response)

    try:
        while True:
            await asyncio.sleep(30)
            await response.write(b": heartbeat\n\n")
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        if response in sse_clients:
            sse_clients.remove(response)

    return response


async def handle_delete_history(request: web.Request) -> web.Response:
    async with history_lock:
        _save_history([])
    await _broadcast({"type": "history_updated"})
    return web.json_response({"status": "cleared"})


def create_app() -> web.Application:
    app = web.Application()

    app.router.add_post("/api/info", handle_info)
    app.router.add_post("/api/download", handle_download)
    app.router.add_post("/api/batch", handle_batch)
    app.router.add_get("/api/history", handle_history)
    app.router.add_get("/api/events", handle_sse)
    app.router.add_delete("/api/history", handle_delete_history)

    static_dir = Path(__file__).parent
    app.router.add_static("/static/", path=str(static_dir), name="static")
    app.router.add_get("/", lambda r: web.FileResponse(str(static_dir / "index.html")))

    cors = aiohttp_cors.setup(app, defaults={
        "*": aiohttp_cors.ResourceOptions(
            allow_credentials=True,
            expose_headers="*",
            allow_headers="*",
        )
    })

    for route in list(app.router.routes()):
        try:
            cors.add(route)
        except Exception:
            pass

    return app


if __name__ == "__main__":
    app = create_app()
    web.run_app(app, host="127.0.0.1", port=8767)
