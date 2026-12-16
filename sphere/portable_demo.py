"""Portable playback of the recorded torus demos, using only the standard library.

This module deliberately does not import serve.py or any quantum/robot packages.
The recorded simulator output and MuJoCo frames are bundled by build_demo_exe.py.
"""

from __future__ import annotations

import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import sys
import threading
import time
import traceback
from urllib.error import HTTPError
from urllib.parse import parse_qs, unquote, urlencode, urlsplit
from urllib.request import urlopen
import webbrowser


APP_NAME = "Torus IK Demos"
MANIFEST_NAME = "asset-manifest.json"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def bundled_site() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "demo_site"


class DemoServer:
    """A loopback-only server whose accessible files are explicitly allowlisted."""

    def __init__(self, root: Path, port: int = 0):
        self.root = root.resolve(strict=True)
        self.manifest = json.loads((self.root / MANIFEST_NAME).read_text(encoding="utf-8"))
        self.assets = self.manifest["assets"]
        if not isinstance(self.assets, dict) or "index.html" not in self.assets:
            raise ValueError("The bundled asset manifest is invalid.")
        for name in self.assets:
            candidate = self.root / name
            if "\\" in name or not candidate.resolve().is_relative_to(self.root):
                raise ValueError("An asset path leaves the bundled demo directory.")

        owner = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "TorusDemo/1.0"

            def log_message(self, _format, *_args):
                pass

            def do_GET(self):
                self._serve(send_body=True)

            def do_HEAD(self):
                self._serve(send_body=False)

            def do_POST(self):
                self.send_error(405, "This player serves recorded demonstrations only.")

            def _serve(self, *, send_body: bool):
                parsed = urlsplit(self.path)
                name = unquote(parsed.path).lstrip("/")
                if name in ("", "index.html"):
                    query = parse_qs(parsed.query)
                    mode = query.get("demo", ["both"])[0]
                    if mode not in ("both", "quikr", "grover"):
                        mode = "both"
                    if query.get("demo") != [mode] or query.get("portable") != ["1"]:
                        location = "/?" + urlencode({"demo": mode, "portable": "1"})
                        self.send_response(302)
                        self.send_header("Location", location)
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    name = "index.html"
                if name not in owner.assets:
                    self.send_error(404, "The requested file is not in this demonstration.")
                    return
                file_path = owner.root / name
                try:
                    data = file_path.read_bytes()
                except OSError:
                    self.send_error(404, "The requested asset is unavailable.")
                    return
                types = {
                    ".html": "text/html; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".js": "text/javascript; charset=utf-8",
                    ".json": "application/json; charset=utf-8",
                    ".png": "image/png",
                }
                self.send_response(200)
                self.send_header("Content-Type", types.get(file_path.suffix, "text/plain; charset=utf-8"))
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                if send_body:
                    try:
                        self.wfile.write(data)
                    except (BrokenPipeError, ConnectionResetError):
                        pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.httpd.daemon_threads = True
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def url(self, mode: str = "both") -> str:
        return self.base_url + "/?" + urlencode({"demo": mode, "portable": "1"})

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def validate_site(server: DemoServer) -> dict:
    """Check the actual HTTP payloads, recording values, and packaged frame files."""
    root = server.root
    for name, expected in server.assets.items():
        if sha256(root / name) != expected:
            raise ValueError(f"The bundled asset has changed: {name}")
    with urlopen(server.base_url + "/", timeout=5) as response:
        if "demo=both&portable=1" not in response.url:
            raise ValueError("The default page did not open the portable two-demo tour.")
        if b"./app.js" not in response.read():
            raise ValueError("The demo HTML did not load.")
    for forbidden in ("/serve.py", "/portable_demo.py", "/.venv/", "/../serve.py"):
        try:
            urlopen(server.base_url + forbidden, timeout=5)
        except HTTPError as error:
            if error.code != 404:
                raise ValueError(f"Unexpected status for {forbidden}: {error.code}") from error
        else:
            raise ValueError(f"An unbundled path was accessible: {forbidden}")

    # Fetch every asset through the frozen server, including every PNG.
    for name, expected in server.assets.items():
        with urlopen(server.base_url + "/" + name, timeout=5) as response:
            actual = hashlib.sha256(response.read()).hexdigest()
            if actual != expected:
                raise ValueError(f"The server returned the wrong asset: {name}")
            if name.endswith(".js") and not response.headers["Content-Type"].startswith("text/javascript"):
                raise ValueError(f"Incorrect JavaScript MIME type for {name}")

    summaries = {}
    image_paths = set()
    for mode in ("quikr", "grover"):
        recording = json.loads((root / "demos" / f"{mode}.json").read_text(encoding="utf-8"))
        frames = recording["frames"]
        if recording["id"] != mode or [frame["progress"]["step"] for frame in frames] != [0, 1, 2]:
            raise ValueError(f"The {mode} recording does not have the expected three stages.")
        for frame in frames:
            if frame["input"]["numBits"] != 2:
                raise ValueError(f"The {mode} lattice is not the recorded two-bit lattice.")
            if not math.isclose(sum(point["probability"] for point in frame["points"]), 1.0, abs_tol=1e-8):
                raise ValueError(f"The {mode} probabilities do not sum to one.")
            current = [pose for pose in frame["robot"]["poses"] if pose["step"] == frame["progress"]["step"]]
            if len(current) != 1 or len(current[0]["recordedFrames"]) != 16:
                raise ValueError(f"The {mode} MuJoCo animation is incomplete.")
            for pose in frame["robot"]["poses"]:
                for image in pose["recordedFrames"]:
                    image_name = image.removeprefix("./")
                    if image_name not in server.assets or not (root / image_name).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError(f"Missing or invalid recorded frame: {image_name}")
                    image_paths.add(image_name)
        probabilities = [frame["progress"]["successProbability"] for frame in frames]
        if mode == "grover" and probabilities != [0.125, 0.78125, 0.9453125]:
            raise ValueError("The Grover recording does not match the demonstrated amplification.")
        if mode == "quikr":
            actual = [(frame["points"][0]["theta"], frame["points"][0]["phi"]) for frame in frames]
            expected = [(0, 0), (math.pi / 2, 0), (math.pi / 2, math.pi / 2)]
            if actual != expected or probabilities != [1, 1, 1]:
                raise ValueError("The QuIKR recording does not match the demonstrated sector stages.")
        summaries[mode] = {"stages": len(frames), "successProbabilities": probabilities}
    if len(image_paths) != 96:
        raise ValueError(f"Expected 96 unique recorded MuJoCo frames, found {len(image_paths)}.")
    # Verify the frozen Tcl/Tk runtime as well as the web assets; no window is shown.
    import tkinter as tk
    probe = tk.Tk()
    probe.withdraw()
    try:
        probe.update_idletasks()
        tk_version = probe.tk.call("info", "patchlevel")
    finally:
        probe.destroy()
    return {
        "ok": True,
        "frozen": bool(getattr(sys, "frozen", False)),
        "assetCount": len(server.assets),
        "verifiedRecordedImages": len(image_paths),
        "assetManifestSha256": sha256(root / MANIFEST_NAME),
        "tkVersion": tk_version,
        "build": server.manifest.get("build", {}),
        "demos": summaries,
    }


def run_window(server: DemoServer, mode: str, open_browser: bool):
    import tkinter as tk
    from tkinter import ttk

    window = tk.Tk()
    window.title(APP_NAME)
    window.geometry("580x352")
    window.minsize(540, 340)
    window.configure(background="#f1eff6")
    style = ttk.Style(window)
    style.theme_use("clam")
    style.configure("TFrame", background="#f1eff6")
    style.configure("TLabel", background="#f1eff6", foreground="#272336", font=("Segoe UI", 10))
    style.configure("Title.TLabel", font=("Segoe UI", 22, "bold"))
    style.configure("TButton", font=("Segoe UI", 11), padding=(15, 10))
    outer = ttk.Frame(window, padding=26)
    outer.pack(fill="both", expand=True)
    ttk.Label(outer, text="Torus IK Demos", style="Title.TLabel").pack(anchor="w")
    ttk.Label(outer, text="QuIKR + Grover-based inverse kinematics", font=("Segoe UI", 12)).pack(anchor="w", pady=(3, 16))
    ttk.Label(
        outer,
        text="Replay the exact six stages shown in the recorded video, with\nprobability changes and the matching MuJoCo arm animations.\nThese are captured simulator results; no circuit recomputation is needed.",
        justify="left",
    ).pack(anchor="w")
    buttons = ttk.Frame(outer)
    buttons.pack(fill="x", pady=(20, 12))
    for label, choice in (("Play both", "both"), ("QuIKR", "quikr"), ("Grover IK", "grover")):
        ttk.Button(buttons, text=label, command=lambda selected=choice: webbrowser.open(server.url(selected))).pack(side="left", padx=(0, 8))
    ttk.Label(outer, text="Keep this window open while viewing the demos.\nClosing it stops the local server.", foreground="#615b70").pack(anchor="w")
    ttk.Button(outer, text="Stop and close", command=window.destroy).pack(anchor="e", pady=(15, 0))
    if open_browser:
        window.after(300, lambda: webbrowser.open(server.url(mode)))
    window.mainloop()


def main() -> int:
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--mode", choices=("both", "quikr", "grover"), default="both")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--headless", action="store_true", help="Serve without a launcher window; Ctrl+C stops it.")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--site-root", type=Path, help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    server = None
    result = None
    exit_code = 0
    try:
        server = DemoServer(arguments.site_root or bundled_site(), arguments.port)
        if arguments.self_test:
            result = validate_site(server)
        elif arguments.headless:
            if not arguments.no_browser:
                webbrowser.open(server.url(arguments.mode))
            if arguments.report:
                arguments.report.write_text(json.dumps({"url": server.url(arguments.mode), "pid": __import__("os").getpid()}, indent=2) + "\n", encoding="utf-8")
            while True:
                time.sleep(0.25)
        else:
            run_window(server, arguments.mode, not arguments.no_browser)
    except KeyboardInterrupt:
        pass
    except Exception as error:
        exit_code = 1
        result = {"ok": False, "error": str(error), "traceback": traceback.format_exc()}
        if not arguments.self_test and not arguments.headless:
            from tkinter import messagebox
            messagebox.showerror(APP_NAME, f"The demo player could not start.\n\n{error}")
    finally:
        if server is not None:
            server.close()
    if result is not None:
        if arguments.report:
            arguments.report.parent.mkdir(parents=True, exist_ok=True)
            arguments.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        if sys.stdout is not None:
            print(json.dumps(result, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
