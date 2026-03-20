"""Supabase PostgreSQL adapter for studio.media_object.

Synchronous psycopg2 implementation for the RunPod Serverless handler.
Mirrors the logic of MediaObjectAdapter from studio-platform.
"""
import logging
import psycopg2
import psycopg2.extras

logger = logging.getLogger("media-ingest.db")


class MediaObjectDB:
    """Synchronous adapter for studio.media_object.

    Methods mirror the async MediaObjectAdapter from studio-platform:
      - get_media_object()   → SELECT by ID
      - update_status()      → UPDATE status + modified_at
      - update_progress()    → UPDATE progress + modified_at
      - save_upload_result() → UPDATE all metadata fields + status='uploaded'
      - save_error()         → UPDATE status='failed' + error_message
    """

    def __init__(self, database_url: str) -> None:
        """Open a PostgreSQL connection.

        Args:
            database_url: PostgreSQL connection string.
                          Example: postgresql://postgres.xxx:pass@db.xxx.supabase.co:5432/postgres
        """
        self._conn = psycopg2.connect(database_url)
        self._conn.autocommit = False

    def close(self) -> None:
        """Close the database connection."""
        if self._conn and not self._conn.closed:
            self._conn.close()

    def get_media_object(self, media_object_id: int) -> dict:
        """Fetch a record from studio.media_object by ID.

        Returns:
            dict with record fields.

        Raises:
            ValueError: if the record does not exist.
        """
        with self._conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(
                """
                SELECT
                    id, user_id, file_name, storage_bucket, storage_path,
                    file_size, media_type, duration_sec, status, progress,
                    source_url
                FROM studio.media_object
                WHERE id = %s
                """,
                (media_object_id,),
            )
            row = cur.fetchone()

        if row is None:
            raise ValueError(f"media_object {media_object_id} not found")

        return dict(row)

    def update_status(self, media_object_id: int, status: str) -> None:
        """Update the status of a record.

        Valid status values: queued, downloading, uploading, uploaded, failed.

        Args:
            media_object_id: Record ID.
            status: New status (queued|downloading|uploading|uploaded|failed).
        """
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE studio.media_object
                SET status = %s, modified_at = now()
                WHERE id = %s
                """,
                (status, media_object_id),
            )
        self._conn.commit()
        logger.info(f"media_object {media_object_id} status → {status}")

    def update_progress(self, media_object_id: int, progress: float) -> None:
        """Update progress value (0.0–100.0).

        Called frequently (~every 2% change). Each call is a separate transaction.
        Frontend receives updates via Supabase Realtime.

        Args:
            media_object_id: Record ID.
            progress: Progress value 0.0–100.0.
        """
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE studio.media_object
                SET progress = %s, modified_at = now()
                WHERE id = %s
                """,
                (round(progress, 1), media_object_id),
            )
        self._conn.commit()

    def save_upload_result(
        self,
        media_object_id: int,
        *,
        file_name: str,
        storage_bucket: str,
        storage_path: str,
        file_size: int,
        duration_sec: float | None,
        source_url: str,
    ) -> None:
        """Save upload result and set status='uploaded', progress=100.

        Args:
            media_object_id: Record ID.
            file_name:       Sanitized file name, e.g. "Video_Title.mp4"
            storage_bucket:  GCS bucket name, e.g. "studio-pub-bucket"
            storage_path:    Full path within the bucket.
            file_size:       File size in bytes.
            duration_sec:    Video duration in seconds (may be None).
            source_url:      Original URL the video was downloaded from.
        """
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE studio.media_object
                SET
                    file_name      = %s,
                    storage_bucket = %s,
                    storage_path   = %s,
                    file_size      = %s,
                    duration_sec   = %s,
                    source_url     = %s,
                    status         = 'uploaded',
                    progress       = 100,
                    modified_at    = now()
                WHERE id = %s
                """,
                (
                    file_name,
                    storage_bucket,
                    storage_path,
                    file_size,
                    duration_sec,
                    source_url,
                    media_object_id,
                ),
            )
        self._conn.commit()
        logger.info(
            f"media_object {media_object_id} upload result saved: "
            f"gs://{storage_bucket}/{storage_path} ({file_size} bytes)"
        )

    def save_error(self, media_object_id: int, error_message: str) -> None:
        """Mark record as failed: status='failed' + error_message (truncated to 1000 chars).

        Args:
            media_object_id: Record ID.
            error_message:   Error text (truncated to 1000 characters).
        """
        with self._conn.cursor() as cur:
            cur.execute(
                """
                UPDATE studio.media_object
                SET
                    status        = 'failed',
                    error_message = %s,
                    modified_at   = now()
                WHERE id = %s
                """,
                (error_message[:1000], media_object_id),
            )
        self._conn.commit()
        logger.error(f"media_object {media_object_id} marked as failed: {error_message[:500]}")
