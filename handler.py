"""RunPod Serverless handler for Media Ingest.

Downloads a video by URL via yt-dlp, uploads it to GCS,
and updates studio.media_object in Supabase.
"""
import os
import logging
from datetime import datetime, timezone

import runpod

from config import Config
from db import MediaObjectDB
from download import download_video
from upload import upload_to_gcs

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("media-ingest")


def handler(event: dict) -> dict:
    """RunPod Serverless handler.

    Args:
        event: {"input": {"media_object_id": int, "youtube_url": str, "user_id": str}}

    Returns:
        dict with result or error.
    """
    inp = event["input"]
    media_object_id = inp["media_object_id"]
    youtube_url = inp["youtube_url"]
    user_id = inp["user_id"]

    config = Config()
    db = MediaObjectDB(config.database_url)
    result = None

    logger.info(f"Starting media ingest: media_object_id={media_object_id}, url={youtube_url}")

    try:
        # ── Step 1: Idempotency guard ────────────────────────────────────────
        #
        # Check that the record exists and has not been processed yet.
        # If status='uploaded' — skip re-processing.
        # Guards against duplicate runs (RunPod may invoke the handler more than once).
        #
        row = db.get_media_object(media_object_id)
        if row["status"] == "uploaded":
            logger.info(f"media_object {media_object_id} already uploaded, skipping")
            return {
                "status": "ok",
                "media_object_id": media_object_id,
                "message": "already uploaded",
            }

        # ── Step 2: status → downloading, progress = 0% ─────────────────────
        #
        # Frontend receives the update via Supabase Realtime.
        #
        db.update_status(media_object_id, "downloading")
        db.update_progress(media_object_id, 0.0)

        # ── Step 3: Download video via yt-dlp ────────────────────────────────
        #
        # Progress callback updates the DB every ~2% of download progress.
        # Download phase maps to 0–70% of overall progress.
        #
        download_dir = "/tmp/media_ingest"
        os.makedirs(download_dir, exist_ok=True)

        def on_download_progress(pct: float) -> None:
            """pct: 0.0–100.0 from yt-dlp. Maps to 0–70% of overall progress."""
            progress = min(pct * 0.7, 70.0)
            db.update_progress(media_object_id, round(progress, 1))

        result = download_video(
            url=youtube_url,
            output_dir=download_dir,
            format_spec=config.yt_dlp_format,
            max_file_size_mb=config.max_file_size_mb,
            proxy=config.yt_dlp_proxy,
            cookies_file=config.yt_dlp_cookies_file,
            on_progress=on_download_progress,
        )

        logger.info(
            f"Download complete: {result['title']} "
            f"({result['file_size'] / 1024 / 1024:.1f} MB, {result['duration_sec']} sec)"
        )

        # ── Step 4: status → uploading, progress = 70% ──────────────────────
        #
        db.update_status(media_object_id, "uploading")
        db.update_progress(media_object_id, 70.0)

        # ── Step 5: Upload to GCS ────────────────────────────────────────────
        #
        # GCS path format: videos/{user_id}_{timestamp}_{sanitized_filename}.mp4
        # Upload progress (0–100%) maps to overall 70–100%.
        #
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
        gcs_key = f"{config.gcs_subfolder}/{user_id}_{ts}_{result['file_name']}"

        def on_upload_progress(pct: float) -> None:
            """pct: 0.0–100.0 from GCS upload. Maps to 70–100% of overall progress."""
            progress = 70.0 + pct * 0.3
            db.update_progress(media_object_id, round(progress, 1))

        bucket_name, storage_path = upload_to_gcs(
            local_path=result["local_path"],
            gcs_key=gcs_key,
            bucket_name=config.gcs_bucket,
            credentials_json=config.gcs_credentials_json,
            project_id=config.gcs_project_id,
            on_progress=on_upload_progress,
        )

        logger.info(f"GCS upload complete: gs://{bucket_name}/{storage_path}")

        # ── Step 6: status → uploaded, save metadata ─────────────────────────
        #
        # Single UPDATE with all metadata fields:
        #   file_name, storage_bucket, storage_path, file_size,
        #   duration_sec, source_url, status='uploaded', progress=100
        #
        db.save_upload_result(
            media_object_id,
            file_name=result["file_name"],
            storage_bucket=bucket_name,
            storage_path=storage_path,
            file_size=result["file_size"],
            duration_sec=result["duration_sec"],
            source_url=youtube_url,
        )

        logger.info(f"Media ingest completed: media_object_id={media_object_id}")

        return {
            "status": "ok",
            "media_object_id": media_object_id,
            "storage_path": storage_path,
            "file_size": result["file_size"],
            "duration_sec": result["duration_sec"],
        }

    except Exception as e:
        # ── Error handling ───────────────────────────────────────────────────
        #
        # On any error:
        # 1. Write status='failed' and error_message to DB
        # 2. Return error dict to RunPod (do NOT raise — that marks the job as FAILED
        #    and may trigger retries, causing duplicate processing)
        #
        logger.error(f"Media ingest failed: media_object_id={media_object_id}, error={e}")
        try:
            db.save_error(media_object_id, str(e))
        except Exception as save_err:
            logger.error(f"Failed to save error to DB: {save_err}")

        return {
            "status": "error",
            "media_object_id": media_object_id,
            "error": str(e),
        }

    finally:
        # ── Cleanup ──────────────────────────────────────────────────────────
        #
        # Remove the downloaded file from /tmp.
        # RunPod Serverless containers are reused between invocations,
        # so /tmp must be cleaned up to avoid filling the disk.
        #
        if result and result.get("local_path"):
            try:
                os.remove(result["local_path"])
                logger.info(f"Temp file removed: {result['local_path']}")
            except OSError:
                pass

        db.close()


# ── RunPod Serverless entrypoint ─────────────────────────────────────────────
if __name__ == "__main__":
    runpod.serverless.start({"handler": handler})
