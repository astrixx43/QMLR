# Capture implementation task and agreed interface

Implement deterministic HyperFrames rendering of the actual torus app, not an iframe or approximation.

You own NEW `sphere/demo-capture.js` and NEW `sphere/build_demo_video.py` plus staged video project files under `sphere/video-project` and final MP4 under `sphere/dist`. Root owns app.js, robot-arm.js, and demo-playback.js; do not edit them.

Root is implementing these interfaces now:

- On `?demo=both&portable=1&capture=1`, app.js imports demo-capture.js and calls exported `setupDemoCapture({ playback, robotArm, render })`.
- `await playback.ready` waits for both recordings to load. Autoplay/timers are disabled in capture=1 mode.
- `playback.states` is an array of the six captured state objects, in QuIKR stages 0,1,2 then Grover steps 0,1,2.
- `playback.seek(index)` synchronously displays that stage using the normal torus/heatmap/readout rendering path and returns a filtered cloned state with one current robot pose.
- `robotArm.setRecordedFrame(state, frameIndex)` synchronously sets robot image and readouts. It is your responsibility to preload/decode ALL PNGs before exposing readiness. It calls the same internal describe() as live arm.
- `render()` synchronously updates controls and renders Three.js/angle labels at the current state.

The exact executable also plays `?demo=both&portable=1`: six stages at **five seconds per stage**, 30 seconds total. Capture must match that sequence. MuJoCo pose uses `state.robot.durationMs` (650ms) and `frameCount` (16) over each stage's initial transition, then holds final frame. Need 1920x1080 output and readable unclipped torus/arm/readouts. Can stage source assets from allowlist (see build_demo_exe.py) into separate composition and inject history.replaceState before app module so query has the three parameters. Composition root should carry proper HyperFrames data-composition-id / data-duration / data-width / data-height. The source page's style should be retained.

Use installed HyperFrames CLI from `tmp/video_runtime/node_modules/hyperframes/bin/hyperframes.mjs`. Source findings in `tmp/video_runtime/RUNTIME_NOTES.md`. Set HYPERFRAMES_BROWSER_PATH to installed Chrome. FFmpeg installed.

Announce/use HyperFrames skill already read by root. Root will inspect final frames and run video checks. Please render if possible, invoke lint, validate, inspect. If failures, write exact findings to `sphere/VIDEO-CAPTURE-RESULT.md`. Messages between agents are unreadable encrypted, so put all important details in this result file and final answer. No need to call root through messages.

Use explicit sandbox escalation for CLI if spawn EPERM; building/capturing local demo is authorized by the user. Do not do native/visible browser UI work.
