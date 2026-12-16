"""Generate editable TikZ and verify the displayed two-bit Boolean oracle.

Run from the repository root with python -m sector_ik.report.generate_geometry_figures.
The main manuscript supplies the sektik drawing macros and palette.
"""
from pathlib import Path
import math

OUT = Path(__file__).resolve().parent / 'figures'
# Wires u0,u1,v0,v1,zv,zu,h,b0,b1. Each list is one diagram column.
COLUMNS = [
 [(2,), (3,)], [(2,3,4)], [(2,), (3,)], [(3,7)], [(4,1,7)],
 [(0,), (1,)], [(0,1,5)], [(0,), (1,)], [(1,8)], [(7,8)],
 [(3,), (4,)], [(5,3,6)], [(6,4,8)], [(5,3,6)], [(3,), (4,)],
 [(0,), (1,)], [(0,1,5)], [(0,), (1,)],
 [(2,), (3,)], [(2,3,4)], [(2,), (3,)],
]

def verify():
    for uraw in range(4):
        for vraw in range(4):
            bits = [(uraw>>i)&1 for i in range(2)] + [(vraw>>i)&1 for i in range(2)] + [0]*5
            initial = bits[:4]
            for column in COLUMNS:
                for gate in column:
                    if all(bits[c] for c in gate[:-1]): bits[gate[-1]] ^= 1
            u, v = (uraw if uraw<2 else uraw-4), (vraw if vraw<2 else vraw-4)
            expected = int((math.atan2(v,u) % math.tau) / (math.pi/2)) if (u or v) else 0
            assert bits[:4] == initial and bits[4:7] == [0]*3
            assert 2*bits[7]+bits[8] == expected, (u,v,bits,expected)

def quadrant():
    lines = [r'\begin{plate}', r'\begin{tikzpicture}[sektik base,x=5.8mm,y=-5.5mm]']
    labels = [r'u_0', r'u_1', r'v_0', r'v_1', r'z_v=0', r'z_u=0', r'h=0', r'0', r'0']
    for row, label in enumerate(labels): lines.append(r'\sektikWire{0}{%d}{22}{$%s$}'%(row,label))
    for x, column in enumerate(COLUMNS,1):
        for gate in column:
            macro = {1:'X',2:'CX',3:'CCX'}[len(gate)]
            lines.append('\\sektik'+macro+'{'+str(x)+'}'+''.join('{'+str(i)+'}' for i in gate))
    for row, label in [(4,'0'),(5,'0'),(6,'0'),(7,'b_0'),(8,'b_1')]:
        lines.append(r'\node[sektik out] at (22,%d) {$%s$};'%(row,label))
    lines += [r'\node[sektik title] at (4,-1.1) {Zero test and $b_0$};',
              r'\node[sektik title] at (10.5,-1.1) {Zero test and $b_1$};',
              r'\node[sektik title] at (18.5,-1.1) {Clear flags};',
              r'\end{tikzpicture}',
              r'\figcap{fig:quadrant-oracle}{Primitive $k=2$ angle oracle for two-bit signed operands $u=u_0-2u_1$ and $v=v_0-2v_1$. The flags $z_v=[v=0]$ and $z_u=[u=0]$ supply the axis corrections in Eq.~\eqref{eq:quadrant}; $h$ expands the three-control toggle into Toffolis. All three auxiliary wires return to zero. Read the output as $b_0b_1$, from most to least significant.}',
              r'\end{plate}']
    (OUT/'quadrant_oracle.tex').write_text('\n'.join(lines)+'\n',encoding='utf8')

def folded():
    lines = [r'\begin{plate}',r'\begin{tikzpicture}[font=\small,line cap=round,line join=round]']
    for index, yaw in enumerate((20,140,300)):
        shift=2.4+5.0*index
        lines += [r'\begin{scope}[shift={(%.2f,0)},x={(1.18cm,-.22cm)},y={(-.50cm,-.48cm)},z={(0cm,1.28cm)}]'%shift,
          r'\draw[axisline] (0,0,0)--(1.45,0,0) node[right] {$x$};',
          r'\draw[axisline] (0,0,0)--(0,1.35,0) node[below left] {$y$};',
          r'\draw[axisline] (0,0,0)--(0,0,1.65) node[left] {$z$};',
          r'\draw[rulecol,densely dashed] plot[domain=0:360,samples=73] ({cos(\x)},{sin(\x)},1);',
          r'\draw[linkline,draw=ink!60] (0,0,0)--(0,0,1);',
          r'\draw[linkline,line width=3.2pt,->,>=stealth] (0,0,1)--({cos(%d)},{sin(%d)},1);'%(yaw,yaw),
          r'\draw[warm,line width=1.0pt,densely dashed,->,>=stealth] ({cos(%d)},{sin(%d)},1)--(0,0,1);'%(yaw,yaw),
          r'\fill[ink] ({cos(%d)},{sin(%d)},1) circle(2pt) node[above right] {$B$};'%(yaw,yaw),
          r'\fill[warm] (0,0,1) circle(2.5pt);',
          r'\node[anchor=east] at (-.08,0,1.18) {$A=\mathrm{tip}$};',
          r'\end{scope}',
          r'\node[text=accent,font=\sffamily\small] at (%.2f,-1.15) {$\alpha=%d^\circ,\quad\beta=\pi$};'%(shift,yaw)]
    lines += [r'\end{tikzpicture}',r'\figcap{fig:folded}{Folded-pose degeneracy in three spatial views. Each solid blue link runs from $A$ to $B$; the thinner dashed orange distal link runs back along the same segment, so the links overlap in this ideal zero-thickness model. Both vectors lie at $z=1$ and are antiparallel. Changing yaw moves $B$ around the dashed circle while the endpoint stays at $A=(0,0,1)$.}',r'\end{plate}']
    (OUT/'folded_pose.tex').write_text('\n'.join(lines)+'\n',encoding='utf8')

if __name__ == '__main__':
    OUT.mkdir(exist_ok=True)
    verify(); quadrant(); folded()
    print('Verified all 16 signed input pairs and generated both editable TikZ figures.')
