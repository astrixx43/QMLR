# Pose frontend implementation

Implemented in `robot-arm.js`, `index.html`, `styles.css`, new `pose-candidates.js`, and new `pose-window.js`.

- Previous/Next controls, mouse wheel over the arm viewport, and focused viewport arrow/Home/End keys browse all configurations with probability strictly greater than 1%. The readout shows the index/count and the original unconditional probability; vectors retain every joint angle. Endpoint wheel events pass through for normal scrolling.
- Every automatically displayed stage resets to its own maximum and candidate list. A new step/session aborts candidate loading; stale images cannot replace a new stage. Manual browsing hides the prior image during loading and supports retry on a render error.
- Legacy recorded two-angle demos reconstruct candidates from their points. Alternate configurations use `/api/robot/demo-frame?demo=quikr|grover&step=...&basisIndex=...&frame=...`; the original maximum can continue using its bundled PNG. Backend has implemented the trusted endpoint.
- Grover `numJoints>2` expands the pose pane using a 520ms FLIP Web Animation. Header/UI controls and the demo toolbar remain above it throughout expansion and restoration. It measures the header/toolbar, adapts to viewport resize, honors reduced motion, suspends drag/resize observers without overwriting saved placement, and restores the prior small-window styles/controls when returning to two joints.
- `planar_chain` is supported and its model note describes N unit-length links, matching the user's clarified preference. Optional Franka packets also have a clear joint-preview note.

Validation: `node --test --test-isolation=none sphere/test-pose-candidates.js sphere/test-pose-window.js sphere/test-robot-arm.js` passed all 18 tests. These cover exact threshold/ties, full vectors, trusted recorded routing, wheel/keyboard boundaries, new-step cancellation, hide/reopen during candidate loading, expansion geometry/restoration, rapid transitions, responsive bounds, reduced motion, and all previous arm playback tests.

Root integration notes:

- Add `pose-candidates.js` and `pose-window.js` to allowlists in `build_demo_exe.py` and `build_demo_video.py` whenever rebuilding those artifacts. This request intentionally does not regenerate the old video/EXE. Existing portable artifacts use static recorded frames and lack a live MuJoCo endpoint for browsing alternate recorded poses; the current Python webpage server supports that feature.
- Root still owns `.multi-joint-mode`, hiding the torus and its controls, and skipping two-angle helpers for N-joint states. The pane expansion itself is driven by `robotArm.update(state.input.numJoints)`.
- Root should visually verify the integrated page's expanded view while testing real streamed multi-joint results. No native browser/visible window was launched by this agent.
