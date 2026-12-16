# Three IK presentation demonstrations

Run `presentation_demos.py` with Python 3.13. Each case has both a compressed
version and an uncompressed version (`--simulator qiskit`) using the same
problem and Grover pass count. All examples use two unit-length links, four
angles per joint (0, 90, 180, 270 degrees), and ten logical qubits.

Zero fractional bits are sufficient for these examples: their Cartesian
positions are integers. The polar example targets radius zero, which is also
represented exactly. It is intended to demonstrate the folded-arm solutions,
rather than precise polar encoding of every other endpoint.

## Setup

Start or restart the webpage server in a separate terminal. Choose a fixed
port so every demo can use the same URL:

```powershell
py -3.13 "C:\Users\parsa\Documents\ChatGPT\QMLR\sphere\serve.py" --port 12783
```

Refresh the webpage after server updates. Before **each** run:

1. Enable **Probability heatmap**.
2. Enable **Pause after each step** for a narrated presentation, or leave it
   unchecked for automatic playback with two seconds between frames.
3. Click **Start Simulation**, then run the selected command below.
4. Use **Next step** to advance one pass, or **Skip to end** to run the
   remainder immediately. Manual presentation pauses have no time limit.

Set these PowerShell variables once in the terminal where you run the demos:

```powershell
$demo = "C:\Users\parsa\Documents\ChatGPT\QMLR\robot_2d\presentation_demos.py"
$server = "http://127.0.0.1:12783/"
```

If your existing server uses port 27175, set `$server` to
`"http://127.0.0.1:27175/"` instead. Use the URL actually printed by the server.

## Case 1: two valid joint configurations

Target `(1,1)`, Cartesian endpoint encoding. Preparation has 16 equally
likely configurations and 12.5% acceptance. Pass 1 raises acceptance to
78.125%; pass 2 reaches 94.53125%. Each accepted configuration has
47.265625% unconditional probability at the end:

- Joint 1 = 0 degrees, joint 2 = 90 degrees.
- Joint 1 = 90 degrees, joint 2 = 270 degrees (equivalent to -90 degrees).

Show the two high-probability heatmap cells and the fading unsuccessful
outcomes. Use **Cross-section**, then **Target slice**, to inspect one peak.
Both joint angles are relative angles; the torus axes are joint coordinates.

```powershell
# Compressed
py -3.13 $demo --case 1 --simulator compressed --visualization-url $server

# Uncompressed: click Start Simulation again first
py -3.13 $demo --case 1 --simulator qiskit --visualization-url $server
```

## Case 2: fold the arm back to the origin

Target `(0,0)`, polar endpoint encoding. Four configurations are accepted:
the second joint is 180 degrees and the first can be 0, 90, 180, or 270 degrees.
Acceptance rises from 25% at preparation to **100% after one pass**. Each
surviving outcome has probability 25%; the other twelve have zero probability
in the ideal simulator and disappear.

Show the entire high-probability tube slice at **phi = 180 degrees**. In
**Cross-section**, choose **Target slice** and scroll to neighboring slices:
the target slice has four measurable outcomes; the others are empty.
The torus still represents the two joint angles when the endpoint uses polar
coordinates. Its phi coordinate is relative joint 2, not endpoint azimuth.

```powershell
# Compressed
py -3.13 $demo --case 2 --simulator compressed --visualization-url $server

# Uncompressed: click Start Simulation again first
py -3.13 $demo --case 2 --simulator qiskit --visualization-url $server
```

## Case 3: why too many Grover passes can hurt

Repeat case 1, but deliberately run four passes instead of the best count of
two. This is a demonstration of overshoot, not the recommended IK setting.

| Stage | Acceptance probability |
|---|---:|
| Preparation | 12.5% |
| Pass 1 | 78.125% |
| Pass 2 | 94.53125% |
| Pass 3 | 33.0078125% |
| Pass 4 | 1.220703125% |

Pause at pass 2 to show successful amplification, then advance to passes 3
and 4. The heatmap shifts toward unsuccessful outcomes. The reference target
stays orange and opaque, while its measurable state's probability falls.

```powershell
# Compressed
py -3.13 $demo --case 3 --simulator compressed --visualization-url $server

# Uncompressed: click Start Simulation again first
py -3.13 $demo --case 3 --simulator qiskit --visualization-url $server
```

## Results and runtime

The launcher prints the expected behavior before the simulation. It saves
each run under `robot_2d/output/presentation_case_<case>_<backend>/`, including
`results.json`, circuit overview, arm/amplification plot, and all streamed
visualization frames. Repeating the same case/backend replaces that run's
outputs; `--output-dir` lets you choose another folder.

The default 256 shots make terminal measurement frequencies useful for a
presentation. Exact probabilities on the webpage come from the simulated
state, so `--shots 1` still produces the same heatmap and amplification history.
Shots are final measurements; Grover passes are the amplification stages.

All examples are intentionally small. Automatic presentation pacing adds
about 8, 6, and 12 seconds for cases 1, 2, and 3 respectively. Manual pauses
last as long as you choose. Use `--no-visualize` for an offline run or
`--visualization-delay 1` for faster automatic playback.

All six offline launcher commands were verified on this machine on
2026-11-25, including saved reports and plots. Measured total run times were
3.2 through 4.9 seconds. Automatic visualization should therefore take roughly
10 through 20 seconds once the webpage is ready. Machine load and waiting
for the webpage or presenter are outside that estimate. Exact success
histories agree between the backends; sampled shot counts can differ.

Compressed mode preserves the exact noiseless distribution at complete
Grover-step boundaries, storing 16 angle amplitudes plus their FK labels.
Qiskit evolves the full gate circuit using 1,024 statevector amplitudes.
Both retain the demonstration's FK lookup and give the same probabilities;
these simulator timings do not establish a quantum hardware speedup.
