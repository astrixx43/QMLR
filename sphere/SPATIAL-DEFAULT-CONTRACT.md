# 3D arm default implementation — user correction

User: "The torus only supports then 2D robot arm. The default should be 3D robot arm".

Implement actual spatial geometry + solver integration, not a planar chain rendered by a 3D camera. Preserve the existing purple unit-link arm style and N-joint capabilities. The default website landing view is a large 3D arm preview. A two-joint PLANAR run may use the torus. Every spatial run (including two yaw/pitch coordinates and sector IK) uses the arm view; don't flatten spatial input onto the torus.

Messages between agents can be encrypted. Write results to SPATIAL-BACKEND-RESULT.md, SPATIAL-RENDERER-RESULT.md, SPATIAL-FRONTEND-RESULT.md and final answer. Read this contract if a message is unreadable. Own only the files assigned below; root owns docs/integration and will resolve cross-file gaps.

## Renderer agent

Own robot_renderer.py, renderer tests, models. Add robotModel/model `spatial_chain` for RobotSpec.unit_arm(N) from robot_3d/robot_models.py: first joint rotates about +Z, its first unit link remains vertical; subsequent links along local +Z pitch about local +Y, cumulative pitch. Endpoint rho=sum(L*sin(cumulative_pitch)), z=L1+sum(L*cos(cumulative_pitch)), x=rho*cos(yaw), y=rho*sin(yaw). N=2 is NOT sector_yaw_pitch (different geometry). All unit links; generic complete angles/fromAngles support; 960x640; camera oblique for 3D not overhead planar; preserve all joints/targets including negative z unrestricted angles. Use same colors/materials as current planar arm. Real FK equality to RobotSpec.unit_arm for2/3/7, real PNG render, interpolation/cache all coords. Existing planar/sector/Panda behavior unchanged.

Optional custom Panda uses existing franka_panda model (all7 angles); matched to RobotSpec nominal Panda already tested. Other arbitrary DH robot files can be rejected clearly for visualize unless easy to represent correctly; don't relabel arbitrary DH as Panda. Do not alter external Menagerie files.

## Backend/solver agent

Own serve.py, robot_pose.py, robot_3d/quantum_ik_3d.py, NEW robot_3d/web_visualization.py, tests, sphere/send_simulation.py if appropriate. Add spatial_chain model validation and `robotDimension:3` metadata propagated in poses. Existing packets with explicit planar metadata still work; legacy theta/phi defaults remain backward compatible so do not reinterpret old planar data as spatial. Root frontend defaults to3D independently of old packet fallback.

Wire format: initial `numBits`, `numJoints`, `robotModel:'spatial_chain'`, `robotDimension:3`, `algorithm:'grover'`, `angles:[N]`, theta/phi ifN2 for old validation, targetPosition:[x,y,z], showTarget:true. Points: N2 theta/phi or angles accepted; N>2 complete angles. Existing strict >1% candidates/probabilities/pacing/pause/skip/cancel retained. The spatial bridge may subclass/reuse planar WebVisualizer transport, but must use the spatial problem's target and exact joint marginal, not reference_angles for a planar target. Add `step_callback` to spatial simulate(), callbacks each actual k=0..R, CLI --visualize/--no-visualize and --visualization-url/delay/timeout. Offline simulation results and defaults should stay correct. Add --visualization-angles only if useful. Default spatial geometry is existing RobotSpec.unit_arm(N); Franka known spec maps to actual Panda only if FK matches; arbitrary DH unsupported visualization should fail explicitly.

Add GET `/api/robot/default-frame` returning a trusted fixed `spatial_chain` preview (3 joints, angles e.g [0.55,0.65,-0.9], same fromAngles, target hidden, final frame15) without starting or modifying a simulation. No arbitrary query angles/model paths. Root/frontend uses it for landing preview; no probability claim. Existing robot endpoints remain intact. Tests include default frame no session side effects, spatial2/3 HTTP streaming with actual simulator unchanged probabilities, full angle vectors, target Z, pause controls.

## Frontend agent

Own app.js, robot-arm.js, index.html, styles.css, new helper modules/frontend tests as needed. Preserve fixed absolute 0–100% heat colors, >1% browsing, N-joint maximize/restore, previous tests. `pose-window.js`/`pose-candidates.js` available to edit if needed.

Landing default must be 3D arm (expanded). Add an obvious display selector e.g `#visualizer-view` with 3D arm selected / 2D torus. Selecting3D while idle shows actual MuJoCo `/api/robot/default-frame`, label as preview/ready, no probability. Selecting2D while idle shows existing manual torus and compact arm. Incoming simulation's declared model/dimension determines view (disable or update selector while active; do not let user create invalid projection). Planar2 input uses torus; planarN>2 arm; spatial_chain, franka_panda, sector_yaw_pitch or robotDimension3 ALWAYS arm even with2 joints. Don't change spatial data to planar. Preserve demo=grover -> planar torus, demo=quikr -> sector3D arm; demo=both follows actual models. Default preview should not race/overwrite a real simulation frame; abort it on new session/run/manual2D. A renderer failure should show a useful retry message, no torus fallback pretending spatial data are planar.

Current app.js `multiJointMode` really means arm-only; extend its predicate and initial-mode handling, rename if useful. Its arm-only applySelectedPoints currently assumes Grover; add sector stage text for spatial sector. Update page headings/subtitle from Torus-only branding to Robot IK / 3D arm default as appropriate. Keep main Start/Next/Stop and demo controls above arm pane, good large image/sidebar responsive layout. Header display selector must remain visible in arm mode (currently .lattice-controls hidden). Existing small-window geometry restored when returning to explicit2D.

No need to regenerate old MP4/EXE; preserve those delivered recordings. Root will update build allowlists for new modules if needed. Production changes should keep source replay working on live Python server.

## Root/integration

Root updates docs with default3D command, tests end-to-end and browser. No new permission question needed; user explicitly chose3D default and same arm style. All subagents should complete work and tests, report files. Avoid touching others' files.
