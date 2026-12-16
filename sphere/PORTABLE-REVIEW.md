# Portable runtime review

Reviewed `portable_demo.py`, `build_demo_exe.py`, current replay controls, and the completed build reports on 2026-12-15.

No material source defect found in the default six-stage replay. The player binds only to 127.0.0.1, chooses an available port, serves an explicit asset allowlist, forces the default URL to `?demo=both&portable=1`, and stops its server when the visible launcher closes. It imports only the Python standard library, so the frozen player has no runtime dependency on the source checkout, Qiskit, MuJoCo, Pillow, or an installed Python.

The staged site has 113 assets, including 96 MuJoCo PNGs and local Three.js modules/license. The source self-test passed hashes and actual HTTP delivery for every asset, both methods' three stages/probabilities, rejected unbundled paths, and Tcl/Tk startup. The staged hashes for app.js and demo-playback.js match the current root files at review time, including the capture-related additions and the shared five-second six-stage sequence.

The executable was successfully built (21,345,054 bytes), but Windows Application Control prevented its launch with WinError 4551. `dist/Torus-IK-Demos.self-test.json` accurately records `ok:false`, `status:execution_blocked`; the source test is separate in `dist/Torus-IK-Demos.source-self-test.json` with `ok:true`. This is an OS application policy block, not an automatic approval-review rejection. Do not present the frozen runtime as tested, and do not alter application-control settings to validate it.

The included `Run-Demos-With-Python.cmd` plus `python-player` folder supplies the identical captured data/website using installed Python's standard library. It must be delivered with its companion folder; the EXE alone contains its own assets. The README clearly distinguishes replay from recomputation and describes the policy limitation.

One non-default limitation: `capture=1` is a development-only URL and dynamically imports demo-capture.js, which is intentionally absent from the portable allowlist. The default portable URLs do not request it, so this does not affect the requested demos. If production HTML/CSS/playback files change after this review, rebuild the executable and fallback to keep the recording and bundle matched.
