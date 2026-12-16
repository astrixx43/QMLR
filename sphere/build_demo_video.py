"""Stage and render the actual torus replay with HyperFrames.

The portable EXE and film use the same six JSON states and MuJoCo images.
Only capture readiness and viewport-specific legibility styling are injected.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


SOURCE = Path(__file__).resolve().parent
WORKSPACE = SOURCE.parent
PROJECT = SOURCE / "video-project"
CLI = WORKSPACE / "tmp/video_runtime/node_modules/hyperframes/bin/hyperframes.mjs"
GSAP = CLI.parent.parent / "dist/vendor/npm/gsap@3.14.2/dist/gsap.min.js"
FILES = (
    "index.html", "styles.css", "app.js", "torus-lattice.js", "cross-section.js",
    "probability-style.js", "probability-surface.js", "robot-arm.js", "panel-drag.js",
    "panel-resize.js", "demo-playback.js", "pose-candidates.js", "pose-window.js", "visualizer-mode.js", "demo-capture.js", "vendor/three.module.js",
    "vendor/three.core.js", "vendor/OrbitControls.js", "vendor/LICENSE",
    "demos/quikr.json", "demos/grover.json",
)

CAPTURE_STYLE = """
/* Same webpage, with readouts sized for the 1920 x 1080 recording viewport. */
.robot-open .stage { right: 540px; }
.robot-open .footer { padding-right: 560px; }
.robot-arm-panel:not([data-resized]) { right: 32px; left: auto; bottom: 218px; width: 480px; height: 510px; max-height: none; }
.robot-arm-panel h2 { font-size: 26px; }
.robot-arm-status { font-size: 16px; }
.robot-arm-readout { font-size: 15px; }
.robot-arm-note { font-size: 13px; }
.robot-arm-key { font-size: 13px; }
.robot-arm-viewport { flex: 1; min-height: 0; position: relative; }
.robot-arm-viewport img { position: absolute; inset: 0; height: 100%; width: 100%; object-fit: contain; }
.robot-arm-body { overflow: visible; }
.demo-controls { bottom: 24px; max-width: 1240px; padding: 18px 22px; }
.demo-heading { font-size: 20px; }
.demo-heading span { font-size: 14px; }
.demo-controls p { max-width: 1100px; font-size: 16px; }
.demo-buttons { font-size: 16px; }
.demo-mode .footer { bottom: 190px; }
.footnote { font-size: 15px; }
.simulation-status { max-width: 440px; font-size: 16px; }
.simulation-controls { max-width: 440px; }
.angle-label { font-size: 17px; }
.target-label strong { font-size: 16px; }
.target-label span { font-size: 15px; }
.probability-legend { width: 248px; font-size: 15px; }
.probability-legend small { font-size: 13px; }
.eyebrow, .subtitle, .lattice-field, .probability-legend small, .section-eyebrow,
.robot-arm-key, .footnote, .demo-heading span { color: #61586f; }
.title-dot { color: #7966ba; }
"""


def stage() -> dict:
    PROJECT.mkdir(exist_ok=True)
    selected = set(FILES)
    for method in ("quikr", "grover"):
        data = json.loads((SOURCE / "demos" / f"{method}.json").read_text(encoding="utf-8"))
        for state in data["frames"]:
            for pose in state["robot"]["poses"]:
                selected.update(url.removeprefix("./") for url in pose["recordedFrames"])
    for name in sorted(selected):
        original = (SOURCE / name).resolve(strict=True)
        if not original.is_relative_to(SOURCE):
            raise ValueError(f"Asset leaves the source site: {name}")
        target = PROJECT / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, target)
    # Renderer-only copies reject live animation scheduling. Their normal app
    # branches are already disabled by capture=1; the guards also catch an
    # accidental future attempt to start a wall-clock Three.js loop.
    three_module = PROJECT / "vendor/three.module.js"
    module_text = three_module.read_text(encoding="utf-8")
    module_text = module_text.replace("requestId = context.requestAnimationFrame( onAnimationFrame );",
        "throw new Error('Realtime Three.js scheduling is disabled in deterministic video capture.');")
    three_module.write_text(module_text, encoding="utf-8")
    three_core = PROJECT / "vendor/three.core.js"
    core_text = three_core.read_text(encoding="utf-8").replace("requestAnimationFrame( resolve );", "resolve(); // No wall-clock yield during deterministic video capture.")
    three_core.write_text(core_text, encoding="utf-8")
    robot = PROJECT / "robot-arm.js"
    robot.write_text(robot.read_text(encoding="utf-8").replace("performance.now()", "(window.__hfThreeTime * 1000 || 0)"), encoding="utf-8")
    playback = PROJECT / "demo-playback.js"
    playback.write_text(playback.read_text(encoding="utf-8").replace("container.querySelector(`#${id}`)", "container.querySelector('#' + id)"), encoding="utf-8")
    stylesheet = PROJECT / "styles.css"
    stylesheet.write_text(stylesheet.read_text(encoding="utf-8").replace("transition: background .15s, border-color .15s;", ""), encoding="utf-8")
    shutil.copyfile(GSAP, PROJECT / "vendor/gsap.min.js")
    html = (PROJECT / "index.html").read_text(encoding="utf-8")
    bootstrap = """<script>
      history.replaceState(null, '', '?demo=both&portable=1&capture=1');
      window.__hf = window.__hf || {};
      window.__hf.buildReady = window.__hf.buildReady || {};
      window.__hf.buildReady.torus = new Promise((resolve, reject) => {
        window.__torusCaptureReady = { resolve, reject };
      });
    </script>
    <script src="./vendor/gsap.min.js"></script>
    <script>
      window.__timelines = window.__timelines || {};
      window.__timelines['torus-demo-recording'] = gsap.timeline({ paused: true });
    </script>"""
    html = html.replace("</head>", f"{bootstrap}<style>{CAPTURE_STYLE}</style></head>")
    html = html.replace('<main class="experience">', '<main id="torus-recording" class="experience" data-composition-id="torus-demo-recording" data-start="0" data-duration="30" data-width="1920" data-height="1080" data-fps="30">')
    # Screen-reader-only text is intentionally outside the visible recording.
    for identifier in ("announcement", "keyboard-help"):
        html = html.replace(f'id="{identifier}"', f'id="{identifier}" data-layout-ignore')
    (PROJECT / "index.html").write_text(html, encoding="utf-8")
    info = {"width": 1920, "height": 1080, "duration": 30, "fps": 30,
            "stages": ["quikr:0", "quikr:1", "quikr:2", "grover:0", "grover:1", "grover:2"],
            "stageSeconds": 5, "assetCount": len(selected)}
    (PROJECT / "capture-manifest.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
    return info


def run_cli(*arguments: str) -> int:
    env = os.environ.copy()
    env["HYPERFRAMES_BROWSER_PATH"] = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    env["PRODUCER_BROWSER_GPU_MODE"] = "software"
    env["PATH"] = str(Path(r"C:\Users\parsa\AppData\Local\Microsoft\WinGet\Links")) + os.pathsep + env.get("PATH", "")
    return subprocess.run(["node", str(CLI), *arguments, str(PROJECT)], cwd=WORKSPACE, env=env).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage-only", action="store_true")
    parser.add_argument("--render-only", action="store_true")
    args = parser.parse_args()
    if not args.render_only:
        print(json.dumps(stage(), indent=2))
    if args.stage_only:
        return 0
    output = SOURCE / "dist/Torus-IK-Demos.mp4"
    output.parent.mkdir(exist_ok=True)
    return run_cli("render", "--output", str(output), "--fps", "30", "--quality", "high", "--workers", "1", "--no-browser-gpu")


if __name__ == "__main__":
    raise SystemExit(main())
