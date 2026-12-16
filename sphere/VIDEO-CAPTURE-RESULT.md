# Video capture status

Implemented `demo-capture.js` and `build_demo_video.py`, staged `video-project`.

- Uses source torus app, same six JSON stages and MuJoCo PNGs as executable.
- HyperFrames hf-seek event drives stage and robot frames synchronously; no iframe.
- Source app/robot/playback hooks are present and used.
- Renderer-only cloned library scheduling is disabled, leaving production libraries untouched.
- Lint: 0 errors, 1 warning for unreachable live HTTP polling timer; reviewed (capture=1 does not enter live polling).
- Normal sandbox CLI spawn EPERM; escalated HyperFrames snapshot successfully launched and is producing frames.
- Current preview captures at 1,6,11,16,21,26 seconds under `sphere/video-project/review-frames`.

The six preview frames were visually inspected: the heatmap advances correctly and both robot models/readouts are visible.

Final `hyperframes check` PASSED:
- Runtime: 0 errors/warnings.
- Layout: 0 issues across 10 samples.
- Motion: 0 errors/warnings.
- Contrast: all 215/215 text checks pass WCAG AA.
- Lint: 0 errors, 1 reviewed inactive live polling timer warning.
- Craft warnings are expected for a literal webpage recording: small utility controls, silent film, deliberate five-second state holds, and a brief Moving-to label.
- Check report: `sphere/video-project/.hyperframes/artifacts/checks/5fbfd633-36f4-40c2-bef3-ff356512bacc.json`.

## Finished video

`C:\Users\parsa\Documents\ChatGPT\QMLR\sphere\dist\Torus-IK-Demos.mp4`

- H.264, 1920x1080, 30/1 fps, 900 frames, exactly 30.000 seconds, silent.
- Size: 1,240,487 bytes.
- SHA256: `fc3077cf2f2cd58d0c2e4f05e5081af52f498e8644725aefee93c4b65c5fd29b`.
- HyperFrames render exited 0 and completed all 900 frames.
- FFmpeg full-file decode to null exited 0 without errors.
- FFprobe confirms resolution, frame count, frame rate and duration.
- Actual MP4 frames at 1,6,11,16,21,26 seconds were extracted and visually inspected. All six correct torus states and model poses are visible.
- `sphere/dist/Torus-IK-Demos-contact-sheet.png` is the six-stage image extracted from the **finished MP4**, not just source snapshots.
- `sphere/dist/Torus-IK-Demos-motion-check.png` shows cropped MP4 frames at 5.0,5.2,5.4,5.6 seconds; visually confirmed actual MuJoCo yaw animation.

The video renders the actual webpage driven by captured solver output. It does not rerun the quantum simulators during playback. Its six-stage order and five-second holds match the portable player's `?demo=both&portable=1`.

Rebuild using `py -3.13 sphere/build_demo_video.py`. The preinstalled HyperFrames runtime and Chrome paths are in that script. Source production libraries are untouched; the staged renderer copies reject realtime scheduling so the page is controlled by hf-seek only.
