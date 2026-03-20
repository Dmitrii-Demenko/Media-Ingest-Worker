# Studio Media Ingest Worker

> RunPod Serverless worker — downloads videos via yt-dlp and stores them in Google Cloud Storage.

---

## Overview

The worker is triggered by a RunPod Serverless job. It downloads a video from any yt-dlp-supported source (YouTube, Instagram, etc.), uploads the file to GCS, and keeps `studio.media_object` in Supabase in sync throughout the process.

The frontend receives live status and progress updates via **Supabase Realtime**.

```
Gateway                              Worker
  │                                    │
  │  POST /v2/{endpoint}/run           │
  │  { media_object_id, url, user_id } │
  ├───────────────────────────────────►│
  │  { id: "job-xxx", status: IN_QUEUE}│  status → downloading  (0%)
  │◄───────────────────────────────────┤  yt-dlp download       (0→70%)
  │                                    │  status → uploading   (70%)
  │                                    │  GCS upload           (70→100%)
  │                                    │  status → uploaded   (100%)
```

### Status machine

```
queued → downloading → uploading → uploaded
           │               │
           └───────────────┴──────────► failed
```

---

## Project structure

```
.
├── handler.py        # RunPod entrypoint — orchestrates the full pipeline
├── db.py             # Supabase adapter — status, progress, result, errors
├── download.py       # yt-dlp wrapper — download with progress callback
├── upload.py         # GCS upload — resumable upload with progress callback
├── config.py         # Configuration from environment variables
├── test_local.py     # Local test runner (no RunPod SDK needed)
├── Dockerfile
├── requirements.txt
└── .env.example
```

---

## Getting started

### Prerequisites

- Python 3.13+
- ffmpeg (`brew install ffmpeg`)
- A Supabase project with a `studio.media_object` table
- A GCS service account with `Storage Object Creator` role

### Local setup

```bash
git clone git@github.com:Dmitrii-Demenko/Media-Ingest-Worker.git
cd Media-Ingest-Worker

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Fill in DATABASE_URL and GCS_CREDENTIALS_JSON in .env
```

### Run a test job

First, create a test record in Supabase:

```sql
INSERT INTO studio.media_object (user_id, file_name, storage_bucket, storage_path, status)
VALUES ('<your-user-uuid>', '', '', '', 'queued')
RETURNING id;
```

Then run the worker locally against that record:

```bash
python test_local.py <media_object_id>
```

---

## Configuration

All configuration is read from environment variables. Copy `.env.example` to `.env` for local development.

### Required

| Variable | Description |
|----------|-------------|
| `DATABASE_URL` | Supabase direct connection string (port **5432**, not the pooler) |
| `GCS_CREDENTIALS_JSON` | Base64-encoded GCS service account JSON key |

### Optional

| Variable | Default | Description |
|----------|---------|-------------|
| `GCS_BUCKET` | `studio-pub-bucket` | Destination GCS bucket |
| `GCS_SUBFOLDER` | `videos` | Path prefix within the bucket |
| `GCS_PROJECT_ID` | `lyrical-catfish-429301-q2` | Google Cloud project ID |
| `YT_DLP_FORMAT` | `bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best` | yt-dlp format selector |
| `MAX_FILE_SIZE_MB` | `5000` | Download size limit in MB |
| `YT_DLP_PROXY` | — | Residential proxy URL (`http://user:pass@host:port`) |
| `YT_DLP_COOKIES_FILE` | — | Path to `cookies.txt` inside the container |

### Encoding credentials

```bash
# Encode the service account key for GCS_CREDENTIALS_JSON
cat sa-uploader.json | base64 | tr -d '\n'
```

### Database URL

Find it in **Supabase Dashboard → Settings → Database → Connection string → URI**.
Use the **Direct connection** tab (port 5432), not Connection Pooler (port 6543).

---

## API

### Input

```json
{
  "input": {
    "media_object_id": 42,
    "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "user_id": "550e8400-e29b-41d4-a716-446655440000"
  }
}
```

| Field | Type | Description |
|-------|------|-------------|
| `media_object_id` | `int` | ID of a pre-existing `studio.media_object` record |
| `youtube_url` | `str` | Any yt-dlp supported URL |
| `user_id` | `str (UUID)` | Used to build the GCS object path |

### Output

**Success**
```json
{
  "status": "ok",
  "media_object_id": 42,
  "storage_path": "videos/550e8400_20260320_1430_Never_Gonna_Give_You_Up.mp4",
  "file_size": 194486222,
  "duration_sec": 213.0
}
```

**Error**
```json
{
  "status": "error",
  "media_object_id": 42,
  "error": "YouTube download failed: HTTP Error 403: Forbidden"
}
```

---

## Deploy to RunPod

### 1. Build and push the Docker image

```bash
docker build -t <your-dockerhub-username>/studio-media-ingest-worker:latest .
docker push <your-dockerhub-username>/studio-media-ingest-worker:latest
```

### 2. Create a Serverless Endpoint

RunPod UI → **Serverless → New Endpoint**:

| Parameter | Value |
|-----------|-------|
| Container Image | `<your-dockerhub-username>/studio-media-ingest-worker:latest` |
| GPU Type | CPU |
| Min Workers | 0 |
| Max Workers | 3 |
| Idle Timeout | 5 s |
| Execution Timeout | 3600 s |

Add the required environment variables under **Endpoint → Edit → Environment Variables**.

### 3. Send a test job

```bash
# Async (returns job_id immediately)
curl -X POST "https://api.runpod.ai/v2/{ENDPOINT_ID}/run" \
  -H "Authorization: Bearer {RUNPOD_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"input": {"media_object_id": 42, "youtube_url": "https://youtu.be/dQw4w9WgXcQ", "user_id": "550e8400-e29b-41d4-a716-446655440000"}}'

# Sync (waits for completion)
curl -X POST "https://api.runpod.ai/v2/{ENDPOINT_ID}/runsync" \
  -H "Authorization: Bearer {RUNPOD_API_KEY}" \
  -H "Content-Type: application/json" \
  -d '{"input": {"media_object_id": 42, "youtube_url": "https://youtu.be/dQw4w9WgXcQ", "user_id": "550e8400-e29b-41d4-a716-446655440000"}}'

# Check job status
curl "https://api.runpod.ai/v2/{ENDPOINT_ID}/status/{JOB_ID}" \
  -H "Authorization: Bearer {RUNPOD_API_KEY}"
```

---

## Progress mapping

The overall 0–100% progress is split between two phases:

```
 0 ──────────────── 70 ──────────────── 100
 │    yt-dlp         │    GCS upload      │
 │  0% → 70%         │   70% → 100%       │
```
