# Shared implementation contract (2026-12-15)

## Root update 18:25

Superseded by the user's clarification below. Root app.js now switches `.multi-joint-mode`, hides stage safely, bypasses all 2-angle lattice helpers for multi points, and retains simulation controls. Root color mapping fixed to 0–100% and regression checked. Renderer: please render multi-joint images at least 960x640 (existing 2-joint 480x320 unchanged) so expanded view remains legible.

## USER CLARIFICATION 18:26 — supersedes previous default

User answered: "If you can, use the same type of arm that is used right now, just with a new number of joints". Therefore **planar_chain is the default for EVERY numJoints >2**, matching the original current planar 2R unit-link geometry/style, extended to N joints. Show the real planar target and all joints, no Franka-preview caveat. Existing planar_2r for2 and sector_yaw_pitch untouched. Franka support can remain optional renderer capability if already done but is NOT needed/default and do not spend more effort on it. Backend: change WebVisualizer's multi-joint default model and tests to planar_chain and matching targetPosition (x,y,0.60 per current model); generic renderer's link/target heights must agree with this. Frontend: no default Franka note. Root app already generic and requires no change for this preference.

Root owns app.js, probability-surface.js, probability-style.js if needed, cross-section.js, their tests, docs, and integration. Frontend agent owns robot-arm.js, index.html, styles.css, new pose-window modules/tests and test-robot-arm.js. Backend agent owns serve.py, robot_pose.py, robot_2d/web_visualization.py and related Python tests. Renderer agent owns robot_renderer.py, models, renderer tests. Do not edit other agents' files.

Root-to-agent followups can be encrypted/unreadable. Put decisions/results in files `POSE-FRONTEND-RESULT.md`, `POSE-BACKEND-RESULT.md`, `POSE-RENDERER-RESULT.md`; read this contract again periodically for root updates. Final answers arrive readable.

## Wire format, backwards compatible

- Existing two-angle theta/phi packets and recorded demo JSON must keep working.
- Initial input optionally includes `numJoints` (default 2), `robotModel` (`planar_2r`, `sector_yaw_pitch`, `franka_panda`, `planar_chain`), and optional `solverModel` string describing geometry. For ALL >2 planar Grover joints, DEFAULT `planar_chain` per user's clarification: same arm as now with N unit links, all driven. Optional Panda capability may remain if already implemented but do not spend further time on it. Current requested integration must work with existing robot_2d Grover `--joints N --visualize` (previously rejected).
- Multi-joint points use `{angles: [N finite radians], probability: p}`. Canonical periodic lattice angles; complete angle vectors, no truncation to first two.
- Two-joint points retain `{theta, phi, probability}`. Pose records also include `angles` and `fromAngles` for generic rendering, while retaining old scalar fields for compatibility.
- Every PoseHistory stage entry has `candidates`: full candidate records for ALL supplied weighted configurations with probability STRICTLY >0.01, sorted descending probability then ascending little-endian basisIndex. At most 99 configurations can exceed 1%; do not renormalize probabilities. Include per-candidate `angles`, `theta`/`phi` when two-angle, `basisIndex`, `probability`, weighted/tie metadata as needed. Entries retain current automatic maximum as before. If none >1%, keep maximum for auto display but disable browsing, say zero >1% candidates.
- For multi-joint streaming, sender can omit probabilities <=1% (preserve the maximum if none >1%) to avoid huge packets; metadata/report must state the threshold and preserve original unconditional probability. Do not renormalize retained candidates. Two-joint sender keeps its full nonzero distribution for torus heatmap.
- GET `/api/robot/frame?sessionId=...&id=...&frame=...&candidate=<basisIndex>` optionally resolves one candidate from that stored stage. Server validates session, pose ID, candidate membership; default request remains automatic maximum. Resolve candidate to a pose with fromAngles set appropriately (can default original stage transition for old behavior). Frontend browsing may request only final frame for chosen candidate; smooth per-step automatic animation continues unchanged.
- Renderer `RobotRenderer.render(pose, frame)` accepts existing scalar model plus generic angle arrays. Cache key must include ALL angles, fromAngles, model, joint count, target data. Panda model loaded from user's Menagerie path and optional env override; no broad asset copies necessary. Actual MuJoCo simulation/forward rendering, not a static mock. For planar_chain use procedural MJCF matching N unit links.

## Frontend behavior

- Pose panel: Previous/Next, candidate index/count/probability/angles, mouse wheel and keyboard navigation through >1% configurations. Do not capture page scrolling unless panel's pose viewport/browser has candidates. Keep auto maximum at every new stage; cancel obsolete candidate frame requests, prevent stale images on session/step changes.
- Recorded two-joint demos also browse all >1% configs. Existing static PNGs contain only the maximum, so candidate navigation should request live MuJoCo by a validated alternate API or use an appropriate client-side live candidate endpoint for recorded modes. Root will integrate if backend needs an endpoint; no guessing nonexistent static frames. If requiring server API support for recorded candidates, add a narrowly allowlisted `/api/robot/demo-frame?demo=quikr|grover&step=0..2&basisIndex=...&frame=...` server endpoint resolving trusted local JSON only. Root can implement this if backend time constrained; clearly document in result.
- When Grover numJoints>2, automatically expand panel over torus but BELOW header/UI controls and demo toolbar. Root sets `.experience.multi-joint-mode` and hides `.stage`, angle labels, heatmap/cross-section widgets (must preserve start/next/stop controls). Frontend `update(state)` controls panel maximize class/state and smooth transition using FLIP / Web Animations (~500ms, reduced-motion honored). Restore previous movable/resizable geometry when returning to two joints. No user-saved placement corruption; drag/resize disabled while expanded. Handle viewport resize, repeated transitions, mid-transition new run, no clipping, no torus underneath multi mode.
- Expanded pane should be responsive, display large MuJoCo image, below UI with controls clickable (panel z-index < header; body toolbars remain above). Root will keep stage stream from calling torus two-angle helpers for N>2.

## Probability colors (root)

Fixed absolute scale 0–100% for whole trial and across steps. Blue/dark=0, yellow=1. Dot relative OPACITY behavior remains independent (existing request). Legend label 100% fixed. Remove per-step hue rescaling in heatmap; consistent absolute hues in dots if useful. Do not regenerate previous video artifacts; current request is webpage features.

## Validation

Add meaningful regression checks: exact >1% cutoff/ties, all joint angles retained, invalid/missing candidate handling, new session cancellation, 3/7 joint real MuJoCo FK/render, smooth maximize/restoration preserving placement, static fixed heatmap mapping across stages. Run existing relevant tests. Use Python sphere/.venv and Node --test --test-isolation=none (sandbox child spawning is restricted). Write result files and final answer; do not wait for unreadable followups.
