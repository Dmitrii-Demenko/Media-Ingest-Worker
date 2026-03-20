"""Google Cloud Storage upload.

Synchronous implementation for the RunPod handler.
Based on GCSObjectStorageAdapter from studio-platform.
"""
import base64
import json
import logging
import os
import tempfile
from typing import Callable, Optional

from google.cloud import storage
from google.oauth2 import service_account

logger = logging.getLogger("media-ingest.upload")

UPLOAD_CHUNK_SIZE = 10 * 1024 * 1024  # 10 MB resumable upload chunks
UPLOAD_TIMEOUT = 3600  # 1 hour


class _ProgressFileWrapper:
    """File object wrapper that tracks upload progress.

    Mirrors _ProgressFileWrapper from studio-platform.

    The GCS library reads the file in chunks via .read(chunk_size).
    On each read() we count the bytes transferred and invoke the callback.
    """

    def __init__(self, fobj, total_size: int, on_progress: Callable[[float], None]):
        self._fobj = fobj
        self._total = total_size
        self._bytes_read = 0
        self._on_progress = on_progress
        self._last_reported = 0.0

    def read(self, size=-1):
        data = self._fobj.read(size)
        if data:
            self._bytes_read += len(data)
            pct = min(self._bytes_read / self._total * 100.0, 100.0) if self._total else 0.0
            # De-duplicate: only report on >= 2% change
            if pct - self._last_reported >= 2.0:
                self._last_reported = pct
                try:
                    self._on_progress(pct)
                except Exception as e:
                    logger.warning(f"on_progress callback failed: {e}")
        return data

    def tell(self):
        return self._fobj.tell()

    def seek(self, *args, **kwargs):
        return self._fobj.seek(*args, **kwargs)


def _get_gcs_client(
    credentials_json: Optional[str],
    project_id: str,
) -> storage.Client:
    """Create a GCS client.

    Two authentication modes:
    1. credentials_json provided → decode base64 → create credentials from JSON
    2. credentials_json not provided → use GOOGLE_APPLICATION_CREDENTIALS env var

    Args:
        credentials_json: Base64-encoded JSON service account key (or None).
        project_id:       Google Cloud Project ID.
    """
    if credentials_json:
        decoded = base64.b64decode(credentials_json)
        key_data = json.loads(decoded)

        tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
        json.dump(key_data, tmp)
        tmp.close()

        try:
            credentials = service_account.Credentials.from_service_account_file(
                tmp.name,
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )
        finally:
            os.unlink(tmp.name)

        return storage.Client(project=project_id, credentials=credentials)

    # Fallback: GOOGLE_APPLICATION_CREDENTIALS
    return storage.Client(project=project_id)


def upload_to_gcs(
    local_path: str,
    gcs_key: str,
    *,
    bucket_name: str,
    credentials_json: Optional[str] = None,
    project_id: str = "lyrical-catfish-429301-q2",
    on_progress: Optional[Callable[[float], None]] = None,
) -> tuple[str, str]:
    """Upload a file to Google Cloud Storage.

    Synchronous equivalent of GCSObjectStorageAdapter.upload_file() from studio-platform.

    Args:
        local_path:       Path to the local file.
        gcs_key:          Destination path in the bucket, e.g. "videos/user_20260320_Video.mp4".
        bucket_name:      GCS bucket name, e.g. "studio-pub-bucket".
        credentials_json: Base64-encoded GCS service account key (or None for default auth).
        project_id:       Google Cloud Project ID.
        on_progress:      Callback(pct: float 0.0–100.0) invoked on progress change.

    Returns:
        tuple[str, str]: (bucket_name, gcs_key)

    Raises:
        FileNotFoundError: if local_path does not exist.
        google.api_core.exceptions.*: on GCS API errors.
    """
    if not os.path.exists(local_path):
        raise FileNotFoundError(f"File not found: {local_path}")

    client = _get_gcs_client(credentials_json, project_id)
    bucket = client.bucket(bucket_name)
    blob = bucket.blob(gcs_key)
    blob.chunk_size = UPLOAD_CHUNK_SIZE

    content_type = "video/mp4"

    if on_progress is not None:
        total_size = os.path.getsize(local_path)
        with open(local_path, "rb") as f:
            wrapped = _ProgressFileWrapper(f, total_size, on_progress)
            blob.upload_from_file(
                wrapped,
                content_type=content_type,
                size=total_size,
                timeout=UPLOAD_TIMEOUT,
            )
    else:
        blob.upload_from_filename(
            local_path,
            content_type=content_type,
            timeout=UPLOAD_TIMEOUT,
        )

    logger.info(f"Uploaded to gs://{bucket_name}/{gcs_key}")
    return bucket_name, gcs_key
