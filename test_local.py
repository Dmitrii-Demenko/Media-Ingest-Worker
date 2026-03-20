"""Local test runner for the handler — no RunPod SDK required.

Usage:
    source .venv/bin/activate
    python test_local.py [media_object_id]
"""
import json
import os
import sys
from pathlib import Path

# Load environment variables from .env
env_file = Path(__file__).parent / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        # Strip optional surrounding quotes
        value = value.strip().strip("'\"")
        os.environ.setdefault(key.strip(), value)

# Default test event — replace media_object_id with a real ID from your DB
TEST_EVENT = {
    "input": {
        "media_object_id": 1,
        "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "user_id": "7f0f47d8-9692-472a-8a57-eddf4fc4ef93",
    }
}

if __name__ == "__main__":
    # Override media_object_id from command-line argument if provided
    if len(sys.argv) > 1:
        TEST_EVENT["input"]["media_object_id"] = int(sys.argv[1])

    print(f"Running handler with input: {json.dumps(TEST_EVENT['input'], indent=2)}")
    print("-" * 60)

    from handler import handler

    result = handler(TEST_EVENT)

    print("-" * 60)
    print(f"Result: {json.dumps(result, indent=2)}")
