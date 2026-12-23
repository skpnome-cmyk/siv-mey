import json
import os
import re
import subprocess
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
YTDLP_PATH = os.path.join(BASE_DIR, "yt-dlp.exe")
FFMPEG_PATH = os.path.join(BASE_DIR, "ffmpeg.exe")
HTML_PATH = os.path.join(BASE_DIR, "web_tool.html")
if not os.path.exists(HTML_PATH):
    HTML_PATH = os.path.join(BASE_DIR, "index.html")

state = {
    "running": False,
    "stop_flag": False,
    "progress": 0,
    "logs": ["Ready."],
    "statuses": [],
    "proc": None,
}
state_lock = threading.Lock()


def add_log(msg):
    with state_lock:
        state["logs"].append(msg)
        if len(state["logs"]) > 200:
            state["logs"] = state["logs"][-200:]


def download_worker(save_dir, items):
    os.makedirs(save_dir, exist_ok=True)
    ytdlp_bin = YTDLP_PATH if os.path.exists(YTDLP_PATH) else "yt-dlp"
    ffmpeg_dir = BASE_DIR if os.path.exists(FFMPEG_PATH) else None

    for idx, item in enumerate(items):
        with state_lock:
            if state["stop_flag"]:
                break
            state["statuses"][idx] = "Downloading..."
            state["progress"] = 0

        url = item["url"]
        media_type = item.get("media_type", "Videos").lower()
        quality = item.get("quality", "Best").lower()
        add_log(f"Starting: {url}")

        if "icon" in media_type:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    data = resp.read()
                base_name = os.path.basename(urlparse(url).path) or f"icon_{idx + 1}.png"
                if "." not in base_name:
                    base_name += ".png"
                out_path = os.path.join(save_dir, base_name)

                target_size = None
                for sz in ("16px", "24px", "32px"):
                    if sz in quality:
                        target_size = int(sz.replace("px", ""))
                        break

                if target_size:
                    try:
                        from PyQt6.QtCore import Qt
                        from PyQt6.QtGui import QImage

                        img = QImage.fromData(data)
                        if not img.isNull():
                            img = img.scaled(
                                target_size,
                                target_size,
                                Qt.AspectRatioMode.KeepAspectRatio,
                                Qt.TransformationMode.SmoothTransformation,
                            )
                            out_path = os.path.splitext(out_path)[0] + f"_{target_size}px.png"
                            img.save(out_path, "PNG")
                        else:
                            with open(out_path, "wb") as f:
                                f.write(data)
                    except Exception:
                        with open(out_path, "wb") as f:
                            f.write(data)
                else:
                    with open(out_path, "wb") as f:
                        f.write(data)

                with state_lock:
                    state["statuses"][idx] = "Done"
                    state["progress"] = 100
                add_log(f"Saved icon: {os.path.basename(out_path)}")
            except Exception as e:
                with state_lock:
                    state["statuses"][idx] = "Failed"
                add_log(f"Icon error: {e}")
            continue

        cmd = [
            ytdlp_bin,
            "--newline",
            "--no-mtime",
            "--windows-filenames",
            "--continue",
            "-P", save_dir,
            "-o", "%(title)s.%(ext)s",
        ]
        if ffmpeg_dir:
            cmd.extend(["--ffmpeg-location", ffmpeg_dir])

        if "mp3" in media_type:
            cmd.extend(["-x", "--audio-format", "mp3", "--audio-quality", "0"])
        elif "photo" in media_type:
            cmd.extend(["--write-thumbnail", "--skip-download", "--convert-thumbnails", "png"])
        else:
            if "4k" in quality:
                fmt = "bestvideo[height<=2160]+bestaudio/best[height<=2160]/best"
            elif "2k" in quality:
                fmt = "bestvideo[height<=1440]+bestaudio/best[height<=1440]/best"
            elif "1080p" in quality:
                fmt = "bestvideo[height<=1080]+bestaudio/best[height<=1080]/best"
            elif "720p" in quality:
                fmt = "bestvideo[height<=720]+bestaudio/best[height<=720]/best"
            else:
                fmt = "bestvideo+bestaudio/best"
            cmd.extend(["-f", fmt, "--merge-output-format", "mp4"])

        cmd.append(url)
        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            with state_lock:
                state["proc"] = proc

            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                m = re.search(r"(\d+(?:\.\d+)?)%", line)
                if m:
                    with state_lock:
                        state["progress"] = int(float(m.group(1)))
                add_log(line)

            proc.wait()
            with state_lock:
                state["proc"] = None
                state["statuses"][idx] = "Done" if proc.returncode == 0 else "Failed"
        except Exception as e:
            with state_lock:
                state["statuses"][idx] = "Failed"
            add_log(f"Error: {e}")

    with state_lock:
        state["running"] = False
        state["proc"] = None
    add_log("Finished.")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _send_json(self, obj, code=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/" or self.path == "/index.html":
            with open(HTML_PATH, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif self.path == "/api/status":
            with state_lock:
                self._send_json({
                    "running": state["running"],
                    "progress": state["progress"],
                    "logs": state["logs"],
                    "statuses": state["statuses"],
                })
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        payload = json.loads(raw.decode("utf-8"))

        if self.path == "/api/download":
            with state_lock:
                if state["running"]:
                    self._send_json({"message": "Already running."}, 400)
                    return
                items = payload.get("items", [])
                save_dir = payload.get("save_dir", "C:\\My Videos")
                state["running"] = True
                state["stop_flag"] = False
                state["progress"] = 0
                state["logs"] = ["Starting download..."]
                state["statuses"] = ["Ready" for _ in items]

            t = threading.Thread(target=download_worker, args=(save_dir, items), daemon=True)
            t.start()
            self._send_json({"message": "Download started."})
        elif self.path == "/api/stop":
            with state_lock:
                state["stop_flag"] = True
                if state["proc"]:
                    try:
                        state["proc"].terminate()
                    except Exception:
                        pass
            self._send_json({"message": "Stopped."})
        else:
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Web Tool running at http://0.0.0.0:{port}")
    server.serve_forever()
