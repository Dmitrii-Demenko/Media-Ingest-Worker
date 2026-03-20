"""Video download via yt-dlp.

Synchronous implementation for the RunPod handler.
Based on YtDlpAdapter from studio-platform.
"""
import os
import re
import logging
from typing import Callable, Optional

import yt_dlp

logger = logging.getLogger("media-ingest.download")


def _sanitize_filename(name: str) -> str:
    """Strip special characters from a filename.

    Rules (mirrors studio-platform yt_dlp_adapter.py _sanitize_filename):
      1. Keep only unicode letters, digits, _, -
      2. Replace whitespace with _
      3. Truncate to 120 characters
      4. Return "video" if result is empty
    """
    clean = re.sub(r"[^\w\s\-]", "", name, flags=re.UNICODE)
    clean = re.sub(r"\s+", "_", clean.strip())
    return clean[:120] or "video"


def download_video(
    *,
    url: str,
    output_dir: str,
    format_spec: str = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
    max_file_size_mb: int = 5000,
    proxy: Optional[str] = None,
    cookies_file: Optional[str] = None,
    on_progress: Optional[Callable[[float], None]] = None,
) -> dict:
    """Download a video by URL via yt-dlp.

    Synchronous equivalent of YtDlpAdapter.download() from studio-platform.

    Args:
        url:              Video URL (YouTube, Instagram, or any yt-dlp supported source).
        output_dir:       Directory to save the file to (/tmp/media_ingest).
        format_spec:      yt-dlp format selector string.
        max_file_size_mb: Maximum file size in MB (default 5000 = 5 GB).
        proxy:            Proxy URL for bypassing 403 errors (residential proxy).
        cookies_file:     Path to cookies.txt for YouTube authentication.
        on_progress:      Callback(pct: float) invoked on every >=2% progress change.
                          pct: 0.0–100.0.

    Returns:
        dict with keys:
            local_path:   str — full path to the downloaded file
            file_name:    str — sanitized file name (e.g. "Video_Title.mp4")
            file_size:    int — file size in bytes
            duration_sec: float | None — duration in seconds
            title:        str — original video title

    Raises:
        RuntimeError: on download failure (wraps yt_dlp.utils.DownloadError)
        RuntimeError: if the downloaded file is not found on disk
    """
    os.makedirs(output_dir, exist_ok=True)

    # ── Progress hook ────────────────────────────────────────────────────────
    #
    # yt-dlp calls this hook on every downloaded chunk.
    # De-duplicate: only invoke on_progress when change >= 2%.
    #
    last_progress = [0.0]

    def _progress_hook(d: dict) -> None:
        if d["status"] != "downloading" or on_progress is None:
            return
        total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        downloaded = d.get("downloaded_bytes", 0)
        if total > 0:
            pct = min(downloaded / total * 100.0, 99.0)
            if pct - last_progress[0] >= 2.0:
                last_progress[0] = pct
                try:
                    on_progress(pct)
                except Exception as e:
                    logger.warning(f"Progress callback failed: {e}")

    # ── yt-dlp options ───────────────────────────────────────────────────────
    outtmpl = os.path.join(output_dir, "%(id)s.%(ext)s")

    ydl_opts = {
        "format": format_spec,
        "outtmpl": outtmpl,
        "merge_output_format": "mp4",
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [_progress_hook],
        "max_filesize": max_file_size_mb * 1024 * 1024,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        # Fallback player client chain to bypass 403 errors
        "extractor_args": {"youtube": {"player_client": ["web_embedded", "web", "android"]}},
    }

    if proxy:
        ydl_opts["proxy"] = proxy

    if cookies_file and os.path.exists(cookies_file):
        ydl_opts["cookiefile"] = cookies_file

    # ── Download ─────────────────────────────────────────────────────────────
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as e:
        raise RuntimeError(f"YouTube download failed: {e}") from e
    except Exception as e:
        raise RuntimeError(f"Unexpected yt-dlp error: {e}") from e

    # ── Verify result ────────────────────────────────────────────────────────
    video_id = info.get("id", "unknown")
    ext = info.get("ext", "mp4")
    local_path = os.path.join(output_dir, f"{video_id}.{ext}")

    if not os.path.exists(local_path):
        raise RuntimeError(f"Downloaded file not found at {local_path}")

    # ── Build result dict ────────────────────────────────────────────────────
    file_size = os.path.getsize(local_path)
    title = info.get("title", video_id)
    duration = info.get("duration")
    sanitized = _sanitize_filename(title)

    logger.info(
        f"Download complete: {title} ({file_size / 1024 / 1024:.1f} MB, {duration} sec)"
    )

    return {
        "local_path": local_path,
        "file_name": f"{sanitized}.mp4",
        "file_size": file_size,
        "duration_sec": float(duration) if duration else None,
        "title": title,
    }
