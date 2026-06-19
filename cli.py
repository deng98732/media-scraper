#!/home/deng1/.hermes/hermes-agent/venv/bin/python
"""Media Scraper CLI — download videos, images, music from the command line."""

import sys
from pathlib import Path

import click
from rich.console import Console
from rich.progress import Progress, BarColumn, TextColumn
from rich.table import Table
from rich.panel import Panel

from core.engine import VideoEngine
from core.image import ImageEngine
from core.utils import detect_platform, detect_type, format_size, get_base_dir

console = Console()


def _progress_bar(engine_name: str, url: str):
    """Download with rich progress bar."""
    with Progress(
        TextColumn("[bold blue]{task.description}"),
        BarColumn(),
        TextColumn("[progress.percentage]{task.percentage:>3.0f}%"),
        TextColumn("•"),
        TextColumn("{task.fields[info]}"),
        console=console,
    ) as progress:

        last_info = {"downloaded": "0 B", "speed": "", "eta": ""}

        def cb(data: dict):
            nonlocal last_info
            status = data.get("status", "")
            if status == "downloading":
                pct = float(data.get("_percent_str", "0%").rstrip("%").strip() or 0)
                size = data.get("_total_bytes_str") or data.get("_downloaded_bytes_str") or ""
                speed = data.get("_speed_str", "")
                eta = data.get("_eta_str", "")
                info = f"{size} {speed}"
                task_id = getattr(cb, "task_id", None)
                if task_id is not None:
                    progress.update(task_id, completed=pct, info=info)
            elif status == "finished":
                task_id = getattr(cb, "task_id", None)
                if task_id is not None:
                    progress.update(task_id, completed=100, info="✅ Done")

        task_id = progress.add_task(f"[cyan]Downloading...", total=100, info="Starting...")
        cb.task_id = task_id

        if engine_name == "video":
            engine = VideoEngine()
            result = engine.download(url, progress_callback=cb)
        elif engine_name == "image":
            engine = ImageEngine()
            result = engine.download(url, progress_callback=cb)
        else:
            console.print(f"[red]Unknown engine: {engine_name}[/red]")
            sys.exit(1)

        if result.get("error"):
            console.print(f"[red]✗ {result['error']}[/red]")
            sys.exit(1)

        path = result.get("path", "")
        title = result.get("title", url)
        console.print(f"\n[green]✓[/green] [bold]{title}[/bold]")
        if path:
            console.print(f"  📁 {path}")


@click.group()
@click.version_option(version="1.0.0", prog_name="media-scraper")
def cli():
    """🎬 Media Scraper — multi-platform media downloader."""
    pass


@cli.command()
@click.argument("url")
@click.option("-q", "--quality", default="best", help="Quality: best, 1080p, 720p, 480p, audio-only")
@click.option("-s", "--subtitle", is_flag=True, help="Download subtitles (Bilibili/YouTube)")
@click.option("-o", "--output", default=None, help="Output directory (default: ~/Downloads/media-scraper/)")
def video(url, quality, subtitle, output):
    """Download a video from YouTube, Bilibili, TikTok, etc."""
    platform = detect_platform(url) or "unknown"
    console.print(f"🔍 [dim]{platform}[/dim] → [cyan]{url[:80]}[/cyan]")

    engine = VideoEngine()
    info = engine.get_info(url)
    if info.get("error"):
        console.print(f"[red]✗ {info['error']}[/red]")
        sys.exit(1)

    # Show formats
    formats = info.get("formats", [])
    if formats:
        table = Table(title="Available Formats", show_header=True, header_style="bold")
        table.add_column("ID", style="dim")
        table.add_column("Format", style="cyan")
        table.add_column("Resolution")
        table.add_column("Size", justify="right")
        for fmt in formats[:10]:
            table.add_row(
                fmt.get("format_id", ""),
                fmt.get("ext", ""),
                fmt.get("resolution", ""),
                format_size(fmt.get("filesize", 0) or 0),
            )
        console.print(table)

    if quality == "best":
        format_id = formats[0]["format_id"] if formats else None
    elif quality == "audio-only":
        format_id = "bestaudio"
    else:
        format_id = quality

    _progress_bar("video", url)


@cli.command()
@click.argument("url")
@click.option("-c", "--count", default=50, help="Max images to download")
@click.option("-o", "--output", default=None, help="Output directory")
def image(url, count, output):
    """Download images from Pinterest, Instagram, Twitter/X, Pixiv."""
    platform = detect_platform(url) or "unknown"
    console.print(f"🖼️  [dim]{platform}[/dim] → [cyan]{url[:80]}[/cyan]")

    engine = ImageEngine()
    info = engine.get_info(url)
    if info.get("error"):
        console.print(f"[red]✗ {info['error']}[/red]")
        sys.exit(1)

    count_preview = info.get("count", "?")
    console.print(f"  📊 ~{count_preview} images available")

    _progress_bar("image", url)


@cli.command()
@click.argument("url")
@click.option("-q", "--quality", default="best", help="Audio quality")
def music(url, quality):
    """Download music/audio (uses VideoEngine with audio-only)."""
    platform = detect_platform(url) or "unknown"
    console.print(f"🎵 [dim]{platform}[/dim] → [cyan]{url[:80]}[/cyan]")

    engine = VideoEngine()
    info = engine.get_info(url)
    if info.get("error"):
        console.print(f"[red]✗ {info['error']}[/red]")
        sys.exit(1)

    console.print(f"  🎤 [bold]{info.get('title', 'Unknown')}[/bold]")
    if info.get("duration"):
        console.print(f"  ⏱️  {info['duration']}s")

    _progress_bar("video", url)


@cli.command()
@click.argument("url")
def info(url):
    """Show media info without downloading."""
    media_type = detect_type(url)
    platform = detect_platform(url) or "unknown"
    console.print(f"[bold]Platform:[/bold] {platform}  |  [bold]Type:[/bold] {media_type}")
    console.print(f"[dim]URL:[/dim] {url}")

    if media_type == "video":
        engine = VideoEngine()
        data = engine.get_info(url)
    elif media_type == "image":
        engine = ImageEngine()
        data = engine.get_info(url)
    else:
        console.print("[red]Unsupported URL[/red]")
        sys.exit(1)

    if data.get("error"):
        console.print(f"[red]{data['error']}[/red]")
        sys.exit(1)

    console.print(f"\n[bold green]{data.get('title', 'Unknown')}[/bold green]")
    if data.get("duration"):
        console.print(f"  ⏱️  Duration: {data['duration']}s")
    if data.get("view_count"):
        console.print(f"  👁️  Views: {data['view_count']:,}")
    if data.get("uploader"):
        console.print(f"  👤 Uploader: {data['uploader']}")

    formats = data.get("formats", [])
    if formats:
        console.print(f"\n  [bold]Formats ({len(formats)}):[/bold]")
        for fmt in formats[:10]:
            size = format_size(fmt.get("filesize", 0) or 0)
            console.print(f"    {fmt.get('format_id','?'):<10} {fmt.get('ext','?'):<6} {fmt.get('resolution','?'):<12} {size}")

    console.print(f"\n[dim]Output: {get_base_dir() / platform / ''}[/dim]")


if __name__ == "__main__":
    cli()
