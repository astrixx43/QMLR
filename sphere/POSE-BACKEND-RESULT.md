# Backend implementation complete

Implemented generic `angles` and `fromAngles` pose metadata, strict >1% candidates sorted by probability/basis index, candidate-scoped live frame routing, and trusted recorded-demo candidate routing at `/api/robot/demo-frame?demo=quikr|grover&step=0..2&basisIndex=...&frame=...`.

`numJoints` is supported (2–16, <=52 combined angle bits for exact JS basis indices). Models support planar_2r, sector_yaw_pitch, franka_panda (<=7), planar_chain. For >2 joints the planar bridge defaults to Franka preview (unused physical joints fixed by renderer), or planar_chain above seven; it sends complete vectors. Packets omit <=1% configurations in arm-only mode, preserving the actual maximum if all are <=1%; original probabilities remain unconditional. Two-angle packets retain their full distribution.

Production changes are in serve.py, robot_pose.py, robot_2d/web_visualization.py. API/bridge regression tests and new multi-joint/candidate tests pass.

Root/frontend can use the specified API now. Candidate source poses deliberately remove `recordedFrames`, so alternate candidates cannot accidentally display the maximum's static PNG.

For arm-only runs whose maximum is <=1%, the single retained representative carries a validated `tieCount` from the full distribution. This keeps a large uniform preparation from being mislabeled as a unique maximum merely because its other sub-threshold configurations were omitted.

Validation: pose history 22/22, existing server API 22/22, robot routing 8/8, and real HTTP/Grover bridge 16/16 passed. The bridge suite includes actual three-joint Grover preparation/iteration with unchanged success probability, seven-joint uniform preparation with correctly preserved 16,384-way tie metadata, and retained unconditional weights summing below one after the >1% cutoff. Existing two-joint sector/Grover behavior, pause/next/skip/cancel, and Qiskit-vs-compressed checks remain passing.

Live candidate request example:

`/api/robot/frame?sessionId=<active session>&id=<stage pose id>&frame=15&candidate=<basisIndex>`

Recorded candidate example:

`/api/robot/demo-frame?demo=grover&step=2&basisIndex=13&frame=15`

Recorded endpoint validates the >1% cutoff against local trusted JSON. It has no effect on the current live simulation. Unknown/stale live candidates do not render. Frame requests never accept client-supplied joint angles or arbitrary model paths.

No old demo JSON, PNG, video, or portable executable artifacts were rewritten. These source changes add live capabilities; the previous frozen player remains a replay of its recorded two-joint demo.

Root integration after user clarification: the default for ALL N>2 is now `planar_chain`, the current arm extended to N unit links. Tests assert the real planar target remains visible. The existing `--joints N --visualize` command works without new options. Optional Franka rendering remains available only when explicitly selected through sender metadata.
