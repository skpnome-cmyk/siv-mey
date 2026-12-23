FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir yt-dlp

WORKDIR /app
COPY web_server.py index.html ./

EXPOSE 8080
CMD ["python", "web_server.py"]
