# Torus simulation recording

## Style Prompt
Record the existing pale lavender Three.js torus webpage and its MuJoCo pose panel. Preserve its visual identity and actual solver output. The film is an inspection of six solver states, so each state holds for five seconds and the actual MuJoCo transition plays at its recorded duration. Use the source webpage as the exact visual reference; this is a simulation recording, not a promotional montage.

## Colors
- `#eeedf3`: lavender page background
- `#faf9ff`: pale panel surfaces
- `#302d3b`: primary text
- `#514466`: purple controls and labels
- `#ff7518`: target markers

The source heatmap additionally uses its existing blue/cyan/yellow probability scale, and green marks the robot tip.

## Typography
Segoe UI, system-ui, sans-serif, as in the original webpage. The capture layout enlarges the existing readouts so full-HD video is readable.

## What NOT to Do
- Do not approximate or redraw the torus with another plotting library.
- Do not invent solver states, percentages, or robot movements.
- Do not add a live iframe, timer-driven playback, decorative transitions, music, or advertising copy.
- Do not hide probability ties or call sector IK a Grover iteration.
- Do not change the ordering or five-second holds used by the executable.
