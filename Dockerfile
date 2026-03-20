FROM python:3.13-slim

# ffmpeg нужен для yt-dlp: merge видео+аудио потоков в MP4
RUN apt-get update && \
    apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Зависимости отдельным слоем (кэширование Docker layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Код приложения
COPY handler.py download.py upload.py db.py config.py ./

# Временная директория для скачанных видео
RUN mkdir -p /tmp/media_ingest

CMD ["python", "handler.py"]
