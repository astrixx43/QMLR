Torus IK Demos — portable Windows player
=======================================

Double-click Torus-IK-Demos.exe. Your default browser opens a local page
and automatically plays the same six stages shown in the demonstration video:

  1. QuIKR: prepared registers (theta = 0, phi = 0)
  2. QuIKR: computed yaw (theta = pi/2, phi = 0)
  3. QuIKR: computed pitch (theta = pi/2, phi = pi/2)
  4. Grover IK: uniform distribution, 12.5% accepted probability
  5. Grover IK: iteration 1, 78.125% accepted probability
  6. Grover IK: iteration 2, 94.53125% accepted probability

Each stage is held for five seconds. The page has Pause, Next, Replay,
and a method selector. Drag the torus to orbit it, scroll to zoom, and
drag or resize the Most likely pose window. The orange marker is the
target angle pair; the probability heatmap shows the evolving state.

The datasets are captured output from the actual QuIKR and Grover
simulators. The arm animations are recorded MuJoCo frames for those stages.
The portable player's recorded arm frames have fixed camera angles. The live
MuJoCo server supports dragging the arm image to orbit and zoom its camera.
This portable player replays the results; it does not recompute quantum
circuits. Python, MuJoCo, and an Internet connection are not needed to play it.
The default browser must support WebGL and JavaScript modules.

Keep the launcher window open while watching. Click Stop and close, or close
the launcher, to stop the loopback-only local server. The executable can be
copied on its own; it contains the site, Three.js, data, and arm images.

Validation
----------
Torus-IK-Demos.self-test.json reports whether the frozen executable could
be tested. Windows Application Control on the recording computer blocked
the new unsigned executable (error 4551), so its frozen runtime test could
not run. No application-control settings were changed.

Torus-IK-Demos.source-self-test.json records the separate source player test:
all bundled assets were checked by SHA256 and served over HTTP; the six
recording stages, 96 MuJoCo PNGs, and Tcl/Tk runtime were validated.
SHA256SUMS.txt identifies the executable.

If your computer also blocks the executable, Run-Demos-With-Python.cmd
plays the identical bundled demo using an installed Python 3 interpreter.
Keep the python-player folder beside that command file. This fallback uses
only Python's standard library; no MuJoCo or quantum packages are needed.

Run another self-test with:
  Torus-IK-Demos.exe --self-test --report result.json

Rebuilding from source
----------------------
From the QMLR workspace in PowerShell:
  py -3.13 -m venv sphere\.build-venv
  sphere\.build-venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
  sphere\.build-venv\Scripts\python.exe sphere\build_demo_exe.py

Output: sphere\dist\Torus-IK-Demos.exe
Builds stage only explicitly selected website assets; scientific libraries,
source simulation servers, virtual environments, and unrelated files are excluded.
Three.js is distributed under its bundled vendor/LICENSE.
