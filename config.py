"""Configuration for RunPod Media Ingest Worker.

All values are read from environment variables.
In RunPod UI they are set under Endpoint → Environment Variables.
"""
import os


class Config:
    """Configuration from environment variables.

    Mapping to studio-platform settings:
      DATABASE_URL         → used by MediaObjectDB
      GCS_BUCKET           → media_ingest_settings.gcs_bucket
      GCS_SUBFOLDER        → media_ingest_settings.gcs_subfolder
      GCS_PROJECT_ID       → gcs_settings.project_id
      GCS_CREDENTIALS_JSON → gcs_settings.credentials_path (base64 instead of file path)
      YT_DLP_FORMAT        → media_ingest_settings.yt_dlp_format
      MAX_FILE_SIZE_MB     → media_ingest_settings.max_file_size_mb
      YT_DLP_PROXY         → NEW (residential proxy support)
      YT_DLP_COOKIES_FILE  → NEW (cookies file support)
    """

    def __init__(self):
        # ── Database ─────────────────────────────────────────────────────────
        #
        # Direct connection to Supabase PostgreSQL (port 5432, NOT the pooler).
        # Format: postgresql://postgres.{ref}:{password}@db.{ref}.supabase.co:5432/postgres
        #
        self.database_url: str = os.environ["DATABASE_URL"]

        # ── Google Cloud Storage ─────────────────────────────────────────────
        #
        # GCS_CREDENTIALS_JSON: base64-encoded JSON service account key.
        # Passed via env because RunPod has no persistent file storage for secrets.
        #
        # How to encode:
        #   cat sa-uploader.json | base64 | tr -d '\n'
        #
        self.gcs_bucket: str = os.getenv("GCS_BUCKET", "studio-pub-bucket")
        self.gcs_subfolder: str = os.getenv("GCS_SUBFOLDER", "videos")
        self.gcs_project_id: str = os.getenv("GCS_PROJECT_ID", "lyrical-catfish-429301-q2")
        self.gcs_credentials_json: str | None = os.getenv("GCS_CREDENTIALS_JSON")

        # ── yt-dlp ───────────────────────────────────────────────────────────
        self.yt_dlp_format: str = os.getenv(
            "YT_DLP_FORMAT",
            "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best",
        )
        self.max_file_size_mb: int = int(os.getenv("MAX_FILE_SIZE_MB", "5000"))

        # ── 403 bypass ──────────────────────────────────────────────────────
        #
        # YT_DLP_PROXY: residential proxy URL.
        #   Format: http://username:password@proxy.smartproxy.com:10001
        #
        # YT_DLP_COOKIES_FILE: path to cookies.txt inside the container.
        #
        self.yt_dlp_proxy: str | None = os.getenv("YT_DLP_PROXY")
        self.yt_dlp_cookies_file: str | None = os.getenv("YT_DLP_COOKIES_FILE")
