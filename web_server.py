import json
import os
import re
import subprocess
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
YTDLP_PATH = os.path.join(BASE_DIR, "yt-dlp.exe")
FFMPEG_PATH = os.path.join(BASE_DIR, "ffmpeg.exe")
COOKIES_PATH = os.path.join(BASE_DIR, "cookies.txt")
MARQUEE_CONFIG_PATH = os.path.join(BASE_DIR, "marquee_config.json")
DEFAULT_DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
HTML_PATH = os.path.join(BASE_DIR, "web_tool.html")
if not os.path.exists(HTML_PATH):
    HTML_PATH = os.path.join(BASE_DIR, "index.html")

state = {
    "running": False,
    "stop_flag": False,
    "progress": 0,
    "logs": ["Ready."],
    "statuses": [],
    "files": [],
    "proc": None,
}
state_lock = threading.Lock()


def add_log(msg):
    with state_lock:
        state["logs"].append(msg)
        if len(state["logs"]) > 200:
            state["logs"] = state["logs"][-200:]


def format_duration(seconds):
    if seconds is None:
        return "N/A"
    try:
        secs = int(float(seconds))
    except Exception:
        return "N/A"
    h, rem = divmod(secs, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h > 0 else f"{m:02d}:{s:02d}"


def get_marquee_config():
    default_cfg = {
        "text": "🎉 សូមស្វាគមន៍មកកាន់ Tool Download Videos & Audio | ទំនាក់ទំនង Telegram: @VM_source | Tel: 098322967 / 099322967 🎉",
        "text_color": "#ffffff",
        "bg_color": "#00557f",
        "speed": 1.0,
    }
    if os.path.exists(MARQUEE_CONFIG_PATH):
        try:
            with open(MARQUEE_CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                default_cfg.update(data)
        except Exception:
            pass
    return default_cfg


def resolve_save_dir(save_dir):
    if os.name != "nt" and (not save_dir or re.match(r"^[A-Za-z]:", save_dir) or "phone" in save_dir.lower()):
        return DEFAULT_DOWNLOAD_DIR
    if os.name == "nt" and (not save_dir or "phone" in save_dir.lower()):
        return "C:\\My Videos"
    return save_dir or DEFAULT_DOWNLOAD_DIR


def download_worker(save_dir, items):
    save_dir = resolve_save_dir(save_dir)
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
                    state["files"][idx] = os.path.basename(out_path)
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
            "--no-continue",
            "--remote-components", "ejs:github",
            "-P", save_dir,
            "-o", "%(title)s.%(ext)s",
        ]
        if ffmpeg_dir:
            cmd.extend(["--ffmpeg-location", ffmpeg_dir])
        if os.path.exists(COOKIES_PATH):
            cmd.extend(["--cookies", COOKIES_PATH])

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

            last_file = None
            for line in proc.stdout:
                line = line.strip()
                if not line:
                    continue
                m = re.search(r"(\d+(?:\.\d+)?)%", line)
                if m:
                    with state_lock:
                        state["progress"] = int(float(m.group(1)))
                m_merge = re.search(r'\[Merger\] Merging formats into "(.+)"', line)
                m_audio = re.search(r'\[ExtractAudio\] Destination: (.+)', line)
                m_dl = re.search(r'\[download\] Destination: (.+)', line)
                m_already = re.search(r'\[download\] (.+) has already been downloaded', line)
                if m_merge:
                    last_file = os.path.basename(m_merge.group(1).strip())
                elif m_audio:
                    last_file = os.path.basename(m_audio.group(1).strip())
                elif m_dl:
                    last_file = os.path.basename(m_dl.group(1).strip())
                elif m_already:
                    last_file = os.path.basename(m_already.group(1).strip())
                add_log(line)

            proc.wait()
            with state_lock:
                state["proc"] = None
                state["statuses"][idx] = "Done" if proc.returncode == 0 else "Failed"
                if proc.returncode == 0 and last_file:
                    state["files"][idx] = last_file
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
        parsed = urlparse(self.path)
        if parsed.path == "/" or parsed.path == "/index.html":
            with open(HTML_PATH, "rb") as f:
                data = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        elif parsed.path in ("/app_icon.png", "/logo_top.png", "/favicon.ico"):
            fname = "app_icon.png" if parsed.path == "/favicon.ico" else parsed.path.lstrip("/")
            fpath = os.path.join(BASE_DIR, fname)
            if os.path.isfile(fpath):
                with open(fpath, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()
        elif parsed.path == "/manifest.json":
            fpath = os.path.join(BASE_DIR, "manifest.json")
            if os.path.isfile(fpath):
                with open(fpath, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/manifest+json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()
        elif parsed.path == "/sw.js":
            fpath = os.path.join(BASE_DIR, "sw.js")
            if os.path.isfile(fpath):
                with open(fpath, "rb") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/javascript; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()
        elif parsed.path in ("/download/sivmey.exe", "/download/sivmey.mobileconfig", "/download/sivmey.apk"):
            fname = os.path.basename(parsed.path)
            download_dir = os.path.join(BASE_DIR, "download")
            fpath = os.path.join(download_dir, fname)
            if fname == "sivmey.exe" and not os.path.isfile(fpath):
                fallback = os.path.join(BASE_DIR, "Tool Download Videos.exe")
                if os.path.isfile(fallback):
                    fpath = fallback
            if os.path.isfile(fpath):
                if fname.endswith(".mobileconfig"):
                    ctype = "application/x-apple-aspen-config"
                elif fname.endswith(".apk"):
                    ctype = "application/vnd.android.package-archive"
                else:
                    ctype = "application/octet-stream"
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", f'attachment; filename="{fname}"')
                self.send_header("Content-Length", str(os.path.getsize(fpath)))
                self.end_headers()
                with open(fpath, "rb") as f:
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            else:
                self._send_json({"error": f"{fname} not uploaded to /app/download/ yet."}, 404)
        elif parsed.path == "/api/status":
            with state_lock:
                self._send_json({
                    "running": state["running"],
                    "progress": state["progress"],
                    "logs": state["logs"],
                    "statuses": state["statuses"],
                    "files": state["files"],
                })
        elif parsed.path == "/api/marquee":
            self._send_json(get_marquee_config())
        elif parsed.path == "/api/files":
            qs = parse_qs(parsed.query)
            folder = resolve_save_dir(qs.get("dir", [""])[0])
            files = []
            if os.path.isdir(folder):
                for name in sorted(os.listdir(folder), key=lambda x: os.path.getmtime(os.path.join(folder, x)), reverse=True):
                    full = os.path.join(folder, name)
                    if os.path.isfile(full) and not name.endswith(".part"):
                        files.append({"name": name, "size": os.path.getsize(full)})
            self._send_json({"dir": folder, "files": files})
        elif parsed.path == "/api/file":
            qs = parse_qs(parsed.query)
            name = os.path.basename(unquote(qs.get("name", [""])[0]))
            folder = resolve_save_dir(qs.get("dir", [""])[0])
            full = os.path.join(folder, name)
            if name and os.path.isfile(full):
                ascii_name = name.encode("ascii", "ignore").decode("ascii") or "download"
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.send_header("Content-Disposition", f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}")
                self.send_header("Content-Length", str(os.path.getsize(full)))
                self.end_headers()
                with open(full, "rb") as f:
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
            else:
                self.send_response(404)
                self.end_headers()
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
                state["files"] = [None for _ in items]

            t = threading.Thread(target=download_worker, args=(save_dir, items), daemon=True)
            t.start()
            self._send_json({"message": "Download started."})
        elif self.path == "/api/open-folder":
            folder = resolve_save_dir(payload.get("dir", ""))
            os.makedirs(folder, exist_ok=True)
            opened = False
            if os.name == "nt":
                try:
                    os.startfile(folder)
                    opened = True
                except Exception:
                    pass
            self._send_json({"opened": opened, "dir": folder})
        elif self.path == "/api/stop":
            with state_lock:
                state["stop_flag"] = True
                if state["proc"]:
                    try:
                        state["proc"].terminate()
                    except Exception:
                        pass
            self._send_json({"message": "Stopped."})
        elif self.path == "/api/duration":
            url = payload.get("url", "").strip()
            duration = "N/A"
            if url:
                ytdlp_bin = YTDLP_PATH if os.path.exists(YTDLP_PATH) else "yt-dlp"
                cmd = [ytdlp_bin, "--no-playlist", "--remote-components", "ejs:github", "--print", "%(duration_string)s"]
                if os.path.exists(COOKIES_PATH):
                    cmd.extend(["--cookies", COOKIES_PATH])
                cmd.append(url)
                try:
                    out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True, timeout=15).strip()
                    if out and out != "NA":
                        duration = out.splitlines()[0].strip()
                except Exception:
                    pass
            self._send_json({"duration": duration})
        elif self.path == "/api/expand-playlist":
            url = payload.get("url", "").strip()
            items = []
            if url:
                ytdlp_bin = YTDLP_PATH if os.path.exists(YTDLP_PATH) else "yt-dlp"
                cmd = [ytdlp_bin, "--flat-playlist", "--dump-single-json"]
                if os.path.exists(COOKIES_PATH):
                    cmd.extend(["--cookies", COOKIES_PATH])
                cmd.append(url)
                try:
                    raw_out = subprocess.check_output(cmd, stderr=subprocess.DEVNULL, text=True, timeout=45)
                    data = json.loads(raw_out)
                    for entry in data.get("entries") or []:
                        if not entry:
                            continue
                        vid_url = entry.get("url") or entry.get("webpage_url")
                        if not vid_url and entry.get("id"):
                            vid_url = f"https://www.youtube.com/watch?v={entry['id']}"
                        if vid_url and not vid_url.startswith("http") and entry.get("id"):
                            vid_url = f"https://www.youtube.com/watch?v={entry['id']}"
                        if vid_url:
                            dur = entry.get("duration_string") or format_duration(entry.get("duration"))
                            items.append({
                                "url": vid_url,
                                "title": entry.get("title") or vid_url,
                                "duration": dur,
                            })
                except Exception:
                    pass
            self._send_json({"items": items})
        elif self.path == "/api/marquee":
            cfg = get_marquee_config()
            for k in ("text", "text_color", "bg_color", "speed"):
                if k in payload:
                    cfg[k] = payload[k]
            with open(MARQUEE_CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            self._send_json(cfg)
        else:
            self.send_response(404)
            self.end_headers()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Web Tool running at http://0.0.0.0:{port}")
    server.serve_forever()
