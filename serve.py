"""Hands out the game as a download: / is a small page, /RushCricket3D.apk the file. A broken download can go on
where it stopped (Range). Nothing else on the machine is reachable. Usage: python3 serve.py [port]"""
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APK = Path(__file__).with_name("RushCricket3D.apk")
PAGE = """<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Rush Cricket 3D</title>
<style>body{margin:0;min-height:100vh;display:grid;place-content:center;text-align:center;background:#081446;color:#fff;font:18px/1.5 system-ui}
h1{font-size:40px;margin:0 0 8px}a{display:inline-block;margin:24px 0;padding:18px 44px;border-radius:16px;background:#ed2138;color:#fff;font-weight:700;font-size:22px;text-decoration:none}</style>
<h1>Rush Cricket 3D</h1><div>Android game, 31 MB</div><div><a href="/RushCricket3D.apk">Download</a></div>""".encode()


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def do_HEAD(self):
        self.go(False)

    def do_GET(self):
        self.go(True)

    def go(self, body):
        path = self.path.split("?")[0]
        if path == "/":
            return self.head(200, "text/html; charset=utf-8", len(PAGE)) or (body and self.wfile.write(PAGE))
        if path != "/RushCricket3D.apk":
            return self.head(404, "text/plain", 0)
        size = APK.stat().st_size
        a, b, code, extra = 0, size - 1, 200, {}
        m = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        tag = f'"{size}-{int(APK.stat().st_mtime)}"'
        if m and self.headers.get("If-Range", tag) == tag:
            a, b = int(m[1]), min(int(m[2] or b), b)
            if a > b:
                return self.head(416, "text/plain", 0, {"Content-Range": f"bytes */{size}"})
            code, extra = 206, {"Content-Range": f"bytes {a}-{b}/{size}"}
        extra |= {"Accept-Ranges": "bytes", "ETag": tag, "Content-Disposition": 'attachment; filename="RushCricket3D.apk"'}
        self.head(code, "application/vnd.android.package-archive", b - a + 1, extra)
        if body:
            with APK.open("rb") as f:
                f.seek(a)
                left = b - a + 1
                try:
                    while left:
                        d = f.read(min(65536, left))
                        self.wfile.write(d)
                        left -= len(d)
                except OSError:
                    self.close_connection = True

    def head(self, code, kind, n, extra=None):
        self.send_response(code)
        for k, v in {"Content-Type": kind, "Content-Length": str(n), **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(sys.argv[1]) if len(sys.argv) > 1 else 8090), H).serve_forever()
