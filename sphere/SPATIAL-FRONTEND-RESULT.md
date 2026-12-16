# Spatial frontend result

Implemented landing 3D arm preview, visible Display selector (3D arm / 2D torus), and model-aware view selection. New `visualizer-mode.js` is imported by app.js and robot-arm.js; add it to build allowlists when rebuilding artifacts.

Actual `/api/robot/default-frame` is used for the default preview. It is labeled Preview only, aborts on a real run/manual2D, and has a useful retry path. Spatial two-joint and sector runs use the expanded arm, not the torus. Planar2 and recorded Grover continue using the torus. Sector arm-only status labels are handled correctly.

Validation: `node --test --test-isolation=none sphere/test-visualizer-mode.js sphere/test-robot-arm.js sphere/test-pose-window.js sphere/test-pose-candidates.js sphere/test-demo-playback.js` passed all 30 tests. These cover preview cancellation by real data/manual2D, no preview probability claim, expanded spatial2 mode, model/dimension/default selection, candidates, recorded routing, maximize/restoration and prior replay behavior. app.js and robot-arm.js syntax checks also pass.

Key integration details:

- Main landing page defaults to `3D arm`, with the torus initially hidden to avoid a wrong-view flash. `?view=torus` is the explicit manual planar option. `demo=grover` uses the planar torus; QuIKR/both initially use the spatial arm. Incoming metadata always wins over a view URL override.
- The Display selector is disabled during a live/waiting run and during recorded demos, so it cannot create an invalid planar projection. Completed/live-idle users can switch manually. Start Simulation aborts any in-flight preview.
- Spatial models recognized: spatial_chain, sector_yaw_pitch, franka_panda, or explicit robotDimension:3. A spatial2 run expands just like larger runs; planar2 restores the compact panel. Sector-only statuses retain their own stage labels/shots rather than Grover wording.
- The preview requests only `/api/robot/default-frame`; its retry requires the updated Python server/renderer. It never POSTs simulation data or invents a probability. Server/model integration and browser visual inspection remain root's next checks.
- New required module: **visualizer-mode.js**. Add it to build_demo_exe.py and build_demo_video.py asset allowlists whenever rebuilding those artifacts. Old delivered MP4/EXE/data were not rewritten.
