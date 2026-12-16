# Robot IK viewer

The 3D arm is the default display. The torus visualizes exactly two planar
joint angles; choose **Display → 2D torus** to explore it manually. Spatial IK
runs, including two-joint spatial runs, use the MuJoCo arm view.

Double-click **Start-Sphere.cmd** to open the viewer in your browser. Keep the
server window open while using it; press **Ctrl+C** in that window to stop.
Python 3 is required for the launcher. Three.js modules are included locally;
the optional MuJoCo arm view needs the Python dependencies described below.

## Live runs from the QuIKR presentation

Double-click [Start-QuIKR-Presentation.cmd](Start-QuIKR-Presentation.cmd) to
open the deck with its local Python server. Keep the launcher terminal open.
The deck has separate NG-QuIK and QuIKR demo slides. Set the target and the
bits per joint, then choose **Launch Python**. NG-QuIK accepts 2–7 joints in
either **2D planar** or **3D spatial** geometry. Planar targets use `z = 0`.
Try `(1,1,0)` for the planar arm or `(1,0,1)` for the spatial arm, with two
joints and two bits per joint. The spatial solver uses the unit-link model
with a vertical first link, base yaw, then pitch joints. The viewer shows the
torus for a two-joint planar run and the expanded arm for spatial or longer
planar runs. NG-QuIK supports 1–6 bits per joint and up to 16 total angle bits.
QuIKR uses its two-joint spatial yaw–pitch arm and 1–6 computed bits per
angle.

With manual playback enabled, choose **Next step** in the embedded viewer to
advance one stage. **Skip to end** finishes the remaining stages without
pauses. **Stop run** cancels the active Python simulation. **Replay recording**
plays the original two-joint example with its recorded parameters.

The two demo slides keep independent simulation sessions. A paused NG-QuIK
run stays available while QuIKR runs on its own slide.

The launcher finds an available loopback port. From a terminal at the project
root, the equivalent command is:

```powershell
sphere\.venv\Scripts\python.exe sphere\presentation_server.py
```

The server uses the sphere environment for MuJoCo when available and runs the
solvers with its base Python installation. To use a different Python with
NumPy and Qiskit installed, pass `--solver-python` and its executable path.

## Viewer controls

- **Display:** choose the default 3D arm preview or the manual 2D torus. A
  simulation selects the view that matches its robot geometry. The initial arm
  image is a preview, with no claimed measurement probability.
- **Left-drag:** orbit the torus or the MuJoCo arm by dragging its image.
- **Scroll or middle-drag:** zoom the torus. Over the arm, scroll zooms when
  there is at most one configuration above 1%; with multiple configurations,
  scroll browses them and Ctrl+scroll zooms the camera.
- **Touch:** one-finger drag orbits either view; pinch zooms the torus.
- **Lattice:** switch between your bit lattice and the original volume lattice.
- **Bits:** choose 1–6 bits for the alternative; the default is `numBits = 2`.
- **Start Simulation:** wait for another program to POST the bit count and
  joint angles. Planar two-joint runs show the torus lattice and orange
  reference point; spatial runs show the MuJoCo arm. Later updates show the
  supplied configurations, probabilities, and solver progress.
- **Pause after each step:** enable before starting to inspect the prepared
  distribution (step 0) and each nonfinal Grover step. The simulator waits
  before evolving the next step. Automatic playback is the default.
- **Next step:** release exactly one paused step. The final step finishes
  automatically without another click.
- **Skip to end:** release the current pause and run the remainder without
  step waits or display delays. This applies until a new simulation starts.
- **Cancel wait / Stop simulation:** stop an initial wait or an active run
  while retaining the last displayed distribution and target.
- **Shell:** show or hide the translucent shell to inspect the volume.
- **Lines:** show or hide all lattice connections, including the gold middle
  circle and radial spokes. The choice persists when changing lattice or bits.
- **Wireframe:** toggle the shell's mesh while keeping the lattice visible.
- **Reset view:** return to the starting camera position.
- **Cross-section:** open a tube slice at a fixed φ. Use the slider,
  Previous/Next buttons, mouse wheel over the circle, or arrow keys while the
  circle is focused to scroll through φ slices. Scrolling wraps around the
  torus. An orange ring on the 3D torus marks the viewed slice.
- **Target slice:** jump to the exact φ of the target, including targets
  between lattice slices. The section shows θ around the circle and keeps
  each point's relative opacity as Grover updates arrive.
- **Probability heatmap:** color the torus surface by outcome probability.
  Dark blue marks low probability; cyan/yellow marks high probability. The
  legend always covers 0–100%: yellow means 100% at every step. The same
  probability keeps the same color throughout the run.
  It starts enabled for the bit lattice and can be toggled independently.
  Hollow point outlines keep every surface lattice location visible on top
  of the map; their colored fills retain probability-based transparency.
- **Robot arm · MuJoCo:** show an animated arm at a highest-probability
  joint configuration for preparation and each Grover step. The panel reports
  its step, joint angles, unconditional probability, and any probability ties.
  Drag the arm image to orbit the MuJoCo camera. Focus it and use +/− to zoom
  or R to reset the camera. Camera movement leaves the joint configuration
  and measured probability unchanged.
  Drag its heading to move the window; its position is saved. Focus the heading
  and use arrow keys to move it, Shift for larger moves, or Home to reset.
  Double-clicking the heading also resets its position.
  Drag the bottom-right corner grip to resize the panel; the arm image keeps
  its proportions and the chosen size is saved. Focus the grip and use arrow
  keys to resize, Shift for larger changes, or Home/double-click to reset size.
  Use **Previous/Next** or the mouse wheel over the pose image to browse every
  configuration with probability strictly greater than 1%, ranked by probability.
  A new Grover step returns to the most likely pose. The readout keeps the
  original unconditional probability; browsing never changes the simulation.
  For spatial runs and planar runs with more than two joints, this panel
  fills the viewer behind the header controls. Spatial unit arms use base yaw
  followed by pitch joints; planar chains use relative joint angles. A
  two-joint planar run restores the movable/resizable panel and torus.
- **Keyboard:** focus the torus using Tab, then use arrows to orbit, `+` / `-`
  to zoom, and Home to reset.

The labels **0, π/2, π, and 3π/2** (0°, 90°, 180°, and 270°) denote the major-circle angle `phi` around the
torus. Zero lies on the torus's local +X axis, and angles increase toward local
+Y before the shared horizontal rotation. Labels stay anchored to the torus
while you orbit, and are visible with the lattice lines hidden. Labels outside
the camera view are hidden to avoid clipping.

## Receiving a simulation result

### Interactive demonstrations

Open the server URL with `?demo=both`, `?demo=quikr` or `?demo=grover`, or choose a **Demos**
link under the page title. The page replays recordings from the actual
simulators in the view appropriate to each arm: spatial QuIKR in MuJoCo and
planar two-joint Grover on the torus, heatmap, and MuJoCo pose panel.
Use **Pause**, **Next**, and **Replay**, or switch methods in the toolbar.
The camera and movable/resizable arm panel remain interactive. Return to live
mode using the toolbar link.

**Both** plays all six stages in order, holding each for five seconds, and then
stops on the final Grover distribution. This is the sequence used in the video
and portable Windows player. See [PORTABLE-DEMO-README.md](PORTABLE-DEMO-README.md)
for the executable, Python fallback, and rebuilding instructions. Both players
replay captured solver output and MuJoCo frames without recomputing circuits.

Both examples use two bits per angle and 16 angle pairs. QuIKR prepares target
`(0,1,2)` for its yaw–pitch arm, with 32 actual shots and no free tails. Its
measured angles move `(0°,0°) → (90°,0°) → (90°,90°)` as the registers are computed.
Grover uses the planar target `(1,1)`. Accepted probability rises from 12.5%
to 78.125% to 94.53125%; two angle pairs each finish at probability 47.265625%.
These demonstrate the displays for different geometries, rather than a matched
algorithm-performance comparison.

The recordings in `demos/` include actual JSON states and MuJoCo-rendered PNG
frames, so automatic replay does not modify the active live simulation or require
MuJoCo to be installed. Browsing alternate recorded poses uses the running
MuJoCo server; those alternate frames are generated on demand. To regenerate
recordings after simulator or model changes, run from
the workspace root:

```powershell
sphere\.venv\Scripts\python.exe sphere\record_demonstrations.py
```

### MuJoCo arm animation

Double-click **Setup-MuJoCo.cmd** once to create a local `.venv` and install
MuJoCo and Pillow. Then use **Start-Sphere.cmd**, which automatically chooses
that environment. The local environment is already installed in this checkout.
To use a fixed port from the workspace root:

```powershell
sphere\.venv\Scripts\python.exe sphere\serve.py --port 12783
```

Click **Start Simulation**, then run an existing planar IK simulator
with `--visualize`, as shown below. No new flags or sender fields are required.
Select **Pause after each step** first to study the arm and torus one step at a
time. Hiding the arm panel keeps its pending poses for reopening; stopping a
run or changing Bits/Lattice holds the last displayed arm image.

The arm images are rendered by MuJoCo on the local Python server. Its
unlimited revolute joints and unit link lengths match the simulator exactly:
`theta` is joint 1 and `phi` is joint 2 relative to link 1. The green tip follows
MuJoCo forward kinematics; the orange target comes from the separate initial
reference pose. The supplied Menagerie Franka and Dynamixel models were
inspected, but their joint count, limits, or geometry differ from this search,
so the self-contained `models/planar_2r.xml` describes the matching two-joint
arm. Larger planar runs generate the same geometry/style with N joints.

The representative maximizes the supplied outcome probability. Numerical ties
use the lowest basis index `thetaIndex + (2 ** numBits) * phiIndex` and display
the number of equally likely poses; angles are never averaged. Legacy point
lists without probabilities display an explicitly labeled unweighted
representative. Empty, all-zero, or partially weighted lists have no pose.
Smooth motion between steps is a kinematic illustration, not extra quantum
states or a dynamics simulation.

The server retains up to 4,096 small pose records per session, independently
of the 500 ms distribution poll. Fast or skipped runs still replay each
retained step in order; the arm's own step label identifies its frame while
it catches up with the torus. A completion repost does not replay the final
pose. New sessions isolate the pose history, and stale image requests return
HTTP 409. The last pose stays visible after completion.

`GET /api/simulation` now includes `robot` with `poses`, `frameCount`,
`durationMs`, and `dropped` (records beyond the history limit). Each pose has
its own `id`, `sessionId`, angles, probability, tie count, and step metadata.
The browser loads the corresponding MuJoCo PNGs from
`/api/robot/frame?sessionId=...&id=...&frame=...`. Rendering dependencies are
loaded lazily; their absence does not stop the torus or simulation API.
Each stage also has a `candidates` list containing all configurations above 1%.
Add `&candidate=<basisIndex>` to render one of that stored stage's candidates.
To orbit an arm image, add `cameraAzimuth`, `cameraElevation`, and `cameraZoom`
together to that frame URL. They are camera offsets in degrees and a distance
multiplier; the same parameters work on `/api/robot/default-frame` and
`/api/robot/demo-frame`. The renderer keeps camera views separate in its image
cache without changing the stored simulation pose.
Interactive requests may add `format=jpeg` for smaller, faster frames; PNG is
still the default for recordings and other API clients.

For example, after **Start Simulation**, run a three-joint Grover search:

```powershell
py -3.13 robot_2d/inverse_kinematics.py --joints 3 --angle-bits 2 --target 1 0 --iterations 1 --visualize --no-export-circuit
```

The torus represents exactly two joint coordinates. Runs with more joints use
only the expanded arm view, with the full angle vector and the same candidate
browsing controls. The multi-joint stream retains configurations above 1%
(or the maximum when none exceed 1%); probabilities keep their original values.

### Spatial Grover IK (default arm geometry)

Start the viewer and click **Start Simulation**. From the repository root, run
the spatial solver in another terminal:

```powershell
py -3.13 robot_3d/ik_cartesian_3d.py --joints 3 --angle-bits 2 --target 0 2 1 --iterations 1 --shots 64 --visualize --no-export-circuit --output-dir tmp/spatial-default-live
```

The default spatial model has a vertical first unit link. Its base joint yaws
around Z; later joints pitch their unit links around their local Y axes. The
solver streams its actual joint probabilities and the true XYZ target after
preparation and each Grover step. A spatial two-joint run also uses the arm
view because its joint geometry is not represented by the planar torus.
Use **Pause after each step** before starting to inspect the evolution with
**Next step**. The selected pose shows all joint angles and configurations
above 1% remain browsable.

### Reversible sector-test IK

The sector circuit now connects using `--visualize`. Start this server, click
**Start Simulation**, and run from the repository root:

```powershell
py -3.13 -m sector_ik target --target -0.3827 0.9239 2 --fraction-bits 7 --prefix-bits 5 --visualize
```

For delayed coordinate measurement with postselection and free low angle bits:

```powershell
py -3.13 -m sector_ik delayed --coord-bits 3 --fraction-bits 0 --prefix-bits 3 --tail-bits 1 --postselect 0 1 2 --shots 8192 --seed 7 --visualize
```

This algorithm computes angle bits by reversible sector comparisons, so its
display uses **Sector stages**, rather than Grover iterations:

1. Inputs prepared (computed angle-prefix wires still zero; free tails prepared).
2. Yaw sector extraction complete.
3. Pitch sector extraction and arithmetic cleanup complete.

These snapshots come from the actual bit-plane sampler as it executes the
emitted gates. The checkpoints add no gates, measurements, or postprocessing
that chooses a different IK answer. Prefix wires not yet computed are shown
at their actual zero values, not as an invented distribution of future answers.
**Pause after each step**, **Next step**, and **Skip to end** work at these
stage boundaries for both Gidney and `--arithmetic cuccaro`.

The renderer switches to the correct yaw–pitch model: a fixed unit vertical
riser, a unit horizontal yaw link, and a unit pitching link. Its endpoint is
`((1+cos(pitch))*cos(yaw), (1+cos(pitch))*sin(yaw), 1+sin(pitch))`.
The sector arm view uses the actual requested Cartesian target. The panel reports the
selected pose's true FK error, so an off-surface target is not presented as
successfully reached. The circuit has no guaranteed nearest-pose mode.

Sector fills and the **Most frequent pose** panel show empirical frequencies
from the sampled shots. Target mode prepares the chosen coordinate words;
delayed mode prepares uniform coordinate superpositions. With `--postselect`,
the displayed frequencies are conditioned on the selected encoded triple and
the page reports retained shots out of all shots. Without postselection it
shows the unconditional angle marginal and hides the target markers. Zero
retained shots produce an empty display. A no-tail known target is ideally
deterministic; free tails and delayed preparation introduce sampling variation.

Visualization supports `prefix-bits + tail-bits` from 1 through 6; larger
resolutions remain available offline. The common `--visualization-url`,
`--visualization-delay`, and `--visualization-timeout` options are supported.
Refresh the page after restarting the updated server to load the movable panel
and sector captions.

### Planar Grover IK

The two-joint IK simulators now send their actual distributions to this page.
From the workspace root, start the server with
`sphere\.venv\Scripts\python.exe sphere\serve.py --no-browser --port 12783`, open
`http://127.0.0.1:12783/`, and click **Start Simulation**. In another terminal
at the workspace root, run:

```powershell
py -3.13 robot_2d/ik_cartesian_2r.py --visualize
# Click Start Simulation again before the next run.
py -3.13 robot_2d/ik_polar_2r.py --visualize
```

Without `--visualize`, the simulators run offline. For these integrations,
`theta` is joint 1 and `phi` is relative joint 2; both are radians. These are
joint coordinates for either endpoint encoding. The initial orange marker
is a reference pose for the true target. Preparation and each Grover step
send every numerically nonzero outcome with its unconditional probability.
More opaque dots are more likely. Each dot uses
`opacity = probability / largest_probability_in_the_current_distribution`.
Initially all equally likely outcomes are fully opaque; lower-probability
outcomes become proportionally more transparent. Bad outcomes generally
remain measurable, so Grover fades them instead of simply removing them.
The cross-section uses the same maximum over the full distribution, even
when its viewed slice contains only weak outcomes. The orange reference
target remains fully opaque. Dot hue uses the same fixed absolute probability
scale as the surface; relative opacity continues to emphasize likely outcomes.
On the torus, neutral hollow outlines mark the full angle grid independently
of the heatmap and the Lines toggle. A hollow site without a probability fill
is a reference grid location, not an additional measurable outcome.
The page displays step, acceptance probability, and completion. See
[the planar project instructions](../robot_2d/README.md#optional-webpage-visualization-for-two-joints)
for CLI controls and saved frame data.

To inspect the run one step at a time, select **Pause after each step** before
**Start Simulation**. Run the same `--visualize` command, then use **Next step**
to advance. You can inspect the target, orbit the camera, and scroll the
cross-section while paused. Toggle the pause option during an active run to
switch between manual and automatic playback. **Skip to end** removes both
human waits and the remaining `--visualization-delay` pacing for that run.
The initial connection still uses `--visualization-timeout`; deliberate human
step waits have no time limit. Restart the Python webpage server after
installing these API changes, then refresh the page.

The probability heatmap is a second view of the same discrete joint-angle
distribution. Each colored cell is centered on one `(theta, phi)` lattice
configuration, with its boundaries halfway to neighboring grid points.
Both angular seams wrap. The cells do not interpolate new valid solutions
between configurations. The legend stays fixed at 0–100% for the entire trial,
so one color always represents one unconditional probability across steps.
Dot opacity remains `probability / largest_probability`, and the labeled
orange target remains opaque. The overlay changes the display, not FK or the
probabilities used by the simulation.

1. Start the local server and open its URL.
2. Click **Start Simulation**. The page shows "Waiting for numBits, θ, and φ…"
   and temporarily hides the lattice until valid values arrive.
3. From another program, POST JSON to `/api/simulation` on the same server.

```json
{"numBits": 3, "theta": 1.5707963267948966, "phi": 0.7853981633974483}
```

`numBits` must be an integer from **1 to 6**. `theta` and `phi` must be finite
numbers in **radians**, and wrap modulo `2π`. `phi` goes around the torus's
middle circle; `theta` goes around the tube cross-section, with zero on the
outer equator. The orange dot uses the same coordinate system as the lattice.
The page switches to the provided bit lattice and shows the received angles.
The point is independent of the Lines toggle.
Its **Target** label follows the orange point like the φ labels, with both
reference angles in degrees. The reference remains visible through every
point-list update and at completion, including empty distributions. It is
separate from the measurable-state dots. A new valid initial input replaces
the reference; cancelling a new wait or changing the lattice does not erase it.

The cross-section panel fixes φ (joint 2) and displays θ (joint 1) around the
tube, with zero at the outer equator. It preserves the viewed slice during
simulation updates. **Target slice** displays the exact reference cut; if
that φ is off-grid, the panel shows the reference without inventing neighboring
measurable states. In Volume lattice mode, the panel shows the tube's interior
lattice profile. The 3D target remains visible while viewing another slice.

For the current preview URL, a PowerShell example is:

```powershell
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:12783/api/simulation' -ContentType 'application/json' -Body '{"numBits":3,"theta":1.5707963267948966,"phi":0.7853981633974483}'
```

Or send from Python, with no additional packages:

The runnable protocol example is `send_simulation.py`. By default it sends a
three-joint spatial arm and two example probability distributions. It does not
compute Grover IK. Click **Start Simulation** and run it from this folder:

```powershell
python send_simulation.py --server http://127.0.0.1:12783
```

Pass `--planar` for the original two-angle torus example (16 then 4 retained
dots with the default three bits). Use `--delay 5` to give each stage five
seconds on screen. For actual spatial Grover evolution, run the solver command
above.

```python
import json
from urllib.request import Request, urlopen

payload = {"numBits": 3, "theta": 1.5707963267948966, "phi": 0.7853981633974483}
request = Request(
    "http://127.0.0.1:12783/api/simulation",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urlopen(request) as response:
    print(json.load(response))
```

Use the actual URL printed by your server if its port differs. To keep a stable
port for another program, run `python serve.py --port 12783`. Keep the server
bound to its default `127.0.0.1` address for local program communication.

The server accepts one initial result per Start Simulation, then any number of
replacement point sets. Invalid initial input returns HTTP 400 and leaves it
waiting; sending initial input before Start or twice returns 409. There is one
simulation per browser Start, and up to 64 sessions can coexist on the server.
Each window polls its own `sessionId`; another window can start, pause, finish,
or stop without replacing that session. Two independently launched solvers
claim waiting windows in Start order. For explicit routing, read
`GET /api/simulation` to find the oldest waiting window and include its
`sessionId` in the initial result POST.

Browser endpoints: `POST /api/simulation/start` starts a new wait,
`GET /api/simulation?sessionId=...` reports that window's state, and
`POST /api/simulation/cancel` with `{"sessionId":"..."}` cancels a wait or run.
An unscoped `GET /api/simulation` is retained for producer discovery; it
returns the oldest waiting session when one exists. An unscoped initial POST
claims one waiting session atomically. Include `sessionId` in all later point
updates so they cannot be confused with another run.

`POST /api/simulation/start` optionally accepts
`{"pauseAfterStep":true}`; omitted input keeps automatic playback. State
snapshots include `playback` with `pauseAfterStep`, `waitingForContinue`,
`pausedStep`, and `skipToEnd`. Send controls to `/api/simulation/control`:

```json
{"sessionId":"the active sessionId", "action":"next", "step":1}
```

`next` releases the matching paused step once and does not queue credits for
future steps. `skip` disables waits and display pacing for the rest of the
run. `pause` and `resume` change the current playback mode. Every control
requires that run's `sessionId`; unavailable sessions or stale Next-step requests
return HTTP 409. These controls are honored by the IK bridge; legacy senders
must also read `playback` and wait if they want manual step control.

## Keeping selected lattice points

After the initial input, POST the surface points to `/api/simulation/points`:

```json
{
  "sessionId": "the sessionId returned by the initial POST",
  "points": [
    {"theta": 0, "phi": 0},
    {"theta": 1.5707963267948966, "phi": 0},
    {"theta": 0, "phi": 1.5707963267948966}
  ]
}
```

Each batch is the complete set of dots to keep. It replaces the previous
selection, so you can send progressively smaller sets or add points back.
Unlisted surface dots and the gold middle-circle dots disappear. The orange
target marker and its label remain visible. Curved connections remain only when both endpoints survive;
the **Lines** toggle still controls their visibility.

Both angles use radians and must identify existing surface lattice nodes:
each is a multiple of `2 * pi / (2 ** numBits)` within `0.000001` radians.
Angles wrap modulo `2π`; repeated pairs are counted once. An empty `points`
array clears the measurable-state dots while retaining the target. Invalid point sets return HTTP 400 and leave the
current selection unchanged. Point sets before initial input, or with a stale
`sessionId`, return HTTP 409.

Use the `sessionId` returned by the initial POST so another browser cannot
receive your updates. `GET /api/simulation?sessionId=...` includes that run's
current `points` (`null` before the first selection) and an increasing
`revision`. The browser polls its own session while the simulation is active.

For legacy point sets without probabilities, opacity rises as fewer dots
remain and reaches full opacity for a single dot. The initial complete bit
lattice is fully opaque.

For a probability-weighted distribution, add `probability` to every point
and optionally include `progress`:

```json
{
  "sessionId": "the active sessionId",
  "points": [
    {"theta": 0, "phi": 1.5707963267948966, "probability": 0.47265625},
    {"theta": 1.5707963267948966, "phi": 4.71238898038469, "probability": 0.47265625}
  ],
  "progress": {"step": 2, "totalSteps": 2, "completed": true, "successProbability": 0.9453125}
}
```

The example above contains only two entries to illustrate the fields; an IK
sender includes all measurable angle pairs, including low-probability ones.
`probability` and `successProbability` must be finite numbers in `[0,1]`.
`step` and `totalSteps` are nonnegative integers, with `step <= totalSteps`;
`completed` is a Boolean. Weighted points use per-dot relative opacity instead
of the count-based opacity rule; uniform probabilities give opacity 1 for all
dots. Nonzero probabilities are not subject to a minimum opacity cutoff.
Set `completed` to true in the last update to
stop browser polling and retain that distribution. Old unweighted point
sets remain supported. `GET /api/simulation` includes `progress` and points.

Choosing **Bits** or **Lattice** manually restores the full lattice and stops
listening to the current session in that tab. **Start Simulation** begins a new
session. Cancelling its initial wait restores the previous view.

## Alternative bit lattice

Set `N = 2 ** numBits`. The default mode has **N gold dots evenly spaced on the
middle circle of the torus**. Around each gold dot are **N green dots evenly
spaced on a circular tube cross-section**, perpendicular to the middle circle's
tangent. These surrounding dots sit on the torus surface.

At two bits, this gives **4 gold center dots plus 16 green surrounding dots:
20 distinct dots in total**. In general there are `N + N * N` dots. Both angular
steps are `2 * Math.PI / N`, with equal spacing within each circle.

Before the shared horizontal rotation, the coordinates are:

```js
const center = [majorRadius * Math.cos(phi), majorRadius * Math.sin(phi), 0];
const surrounding = [
  (majorRadius + tubeRadius * Math.cos(theta)) * Math.cos(phi),
  (majorRadius + tubeRadius * Math.cos(theta)) * Math.sin(phi),
  tubeRadius * Math.sin(theta),
];
```

The gold dots connect along the middle circle. Green dots connect around each
tube cross-section with circular arcs, and matching green dots connect along
the torus. Radial spokes connect each center to its surrounding dots. Both
angular seams close cleanly. Use **Volume lattice** for the volume-filling grid.

## Volume lattice

The torus retains your major radius `1.35`, tube radius `0.4`, and horizontal
orientation. A triangular lattice fills the circular tube cross-section, with
neighboring sites exactly `0.14` units apart. Each site becomes a closed circle
of dots around the torus. Each circle's count scales with its radius, keeping
the outer side as densely sampled as the inner side. There are **1,877 dots on
31 rings**, including points deep inside the tube, not just on its surface.

Each circle has exactly equal arc spacing. Between circles the arc spacing is
`0.13905`–`0.14110`, within 0.8% of the `0.14` target: closing circles requires
integer dot counts. Cross-ring connections can be slightly longer when angular
samples do not align; not every connecting edge has identical length.

Dots on a ring connect with circular arcs. Adjacent rings connect by smoothly
interpolating the tube coordinates and shortest torus angle. These curves stay
inside the volume and join across the angular seam, rather than cutting across
the central hole. They are torus-following curves, not shortest geodesics.

Change `majorRadius`, `tubeRadius`, and `dotSpacing` near the start of
`createTorus` in `app.js` to adjust the shape and density. Hide the shell to see
all the interior structure. The original folder and launcher names are retained.

To start without automatically opening a browser:

```powershell
python serve.py --no-browser --port 8765
```

Open the URL printed by the server. Use the launcher or an HTTP server instead
of opening `index.html` directly, because browsers load JavaScript modules over
HTTP.

## Files

- `index.html`: page and local module import map.
- `app.js`: Three.js torus, lighting, volume lattice, and OrbitControls.
- `torus-lattice.js`: `buildTorusLattice` for the volume grid and `buildTorusGraph`
  for your alternative bit-based formula, both with neighbor connections.
- `test-torus-lattice.js`: geometry checks; run `node test-torus-lattice.js`.
- `cross-section.js`: scrollable tube profile and probability/target rendering.
- `probability-style.js`: shared probability-to-opacity rule for both views.
- `probability-surface.js`: torus heatmap cells and probability color scale.
- `test-probability-surface.js`: grid, seam, and color-scale checks.
- `test-probability-style.js`: relative opacity checks; run `node test-probability-style.js`.
- `test-cross-section.js`: periodic slices, target references, and distribution
  checks; run `node test-cross-section.js`.
- `styles.css`: responsive page styling.
- `serve.py`: loopback-only local server and simulation JSON API.
- `test_serve.py`: HTTP checks; run `python test_serve.py`.
- `robot-arm.js`: session-aware playback of MuJoCo arm frames in the webpage.
- `arm-camera.js`: pointer, touch, and zoom controls for the MuJoCo camera.
- `panel-drag.js`: saved pointer/touch/keyboard positioning for the pose window.
- `robot_pose.py`: maximum-probability pose selection and per-step history.
- `robot_renderer.py`: thread-owned MuJoCo offscreen renderer and image cache.
- `models/planar_2r.xml`: exact unit-link, unlimited-joint arm model.
- `models/sector_yaw_pitch.xml`: unit riser/yaw/pitch arm for the sector circuit.
- `requirements.txt`, `Setup-MuJoCo.cmd`: optional arm dependencies and setup.
- `test_robot_pose.py`, `test_robot_renderer.py`, `test_robot_api.py`: arm
  selection, real FK/rendering, thread lifetime, and HTTP integration checks.
- `test-robot-arm.js`: queued steps, completion, session changes, and stopping.
- `vendor/`: Three.js 0.186.1 modules and its MIT license, copied from
  `C:\Users\parsa\Documents\three.js-master`.

The implementation follows the local `TorusGeometry` and `OrbitControls`
documentation. `three.module.js` depends on `three.core.js`; both are included.
The original library checkout is unchanged.
