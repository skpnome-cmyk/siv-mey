FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg curl unzip ca-certificates && rm -rf /var/lib/apt/lists/*
RUN curl -fsSL https://deno.land/install.sh | DENO_INSTALL=/usr/local sh
RUN pip install --no-cache-dir "yt-dlp[default]"

WORKDIR /app
COPY web_server.py index.html cookies.txt marquee_config.json app_icon.png logo_top.png manifest.json sw.js ./
COPY download/sivmey.mobileconfig ./download/sivmey.mobileconfig

EXPOSE 8080
CMD ["python", "-u", "web_server.py"]
