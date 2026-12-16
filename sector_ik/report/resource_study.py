"""Reproduce QuIKR logical sweeps and Microsoft surface-code estimates.

From the repository root:
  python -m sector_ik.report.resource_study --logical-only
  python -m sector_ik.report.resource_study --estimator-path tmp/resource_deps

Dependencies: qiskit, matplotlib; physical estimates additionally require
Microsoft qdk (this study used 1.35.0). No cloud account or QPU is used.
The physical model consumes aggregate logical counts using PSSPC, not a
hardware transpilation of the dynamic circuit. Full CCX gates are charged
seven T gates and temporary AND computations four T gates, matching the
manuscript's explicit decomposition. Do not additionally charge CCZ counts.
"""
from __future__ import annotations
import argparse
import csv
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import sys

from sector_ik.circuit import Format, build_circuit
from sector_ik.sectors import sector_coefficients

HERE = Path(__file__).resolve().parent
DATA = HERE/'data'
FIGURES = HERE/'figures'

def count(w, f, k, p, arithmetic):
    layout = build_circuit(Format(width=w, fraction=f, prefix=k, precision=p),
                           target=(0,0,0), arithmetic=arithmetic)
    ops = layout.circuit.count_ops()
    ccx, temporary = int(ops.get('ccx',0)), int(ops.get('temporary_and',0))
    terminal = 3*w + 2*k
    measurements = int(ops.get('measure',0))
    assert measurements == terminal + temporary
    return dict(w=w,F=f,k=k,P=p,arithmetic=arithmetic,
                logical_qubits=layout.circuit.num_qubits,
                full_toffoli=ccx,temporary_and=temporary,
                nonlinear=ccx+temporary,t_count=7*ccx+4*temporary,
                measurements=measurements,carry_measurements=measurements-terminal,
                cnot=int(ops.get('cx',0)),cuts_per_joint=max(0,2**(k-2)-1),
                angle_step_deg=360/2**k)

def logical():
    rows=[]
    for variable, values in [('w',range(4,13)),('k',range(2,10)),('P',range(3,13))]:
        for value in values:
            w,f,k,p=10,7,5,7
            if variable=='w': w=value; f=w-3
            elif variable=='k': k=value
            else: p=value
            try: sector_coefficients(k,p)
            except ValueError as exc:
                print(f'Skipped {variable}={value}: {exc}')
                continue
            for arithmetic in ('cuccaro','gidney'):
                row=count(w,f,k,p,arithmetic)
                rows.append(dict(sweep=variable,value=value,**row))
    with (DATA/'logical_scaling.csv').open('w',newline='',encoding='utf8') as fp:
        writer=csv.DictWriter(fp,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
    refs={a:count(10,7,5,7,a) for a in ('cuccaro','gidney')}
    assert (refs['cuccaro']['logical_qubits'],refs['cuccaro']['t_count'])==(174,37338)
    assert (refs['gidney']['logical_qubits'],refs['gidney']['t_count'])==(201,15168)
    return rows,refs

def plot(rows):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.ticker import MaxNLocator
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':9,'axes.spines.top':False,
                         'axes.spines.right':False,'pdf.fonttype':42,'ps.fonttype':42})
    fig,axes=plt.subplots(2,3,figsize=(8.1,5.3),layout='constrained')
    colors={'cuccaro':'#1a576d','gidney':'#974e27'}
    for col,variable in enumerate(('w','k','P')):
        for a in ('cuccaro','gidney'):
            part=[r for r in rows if r['sweep']==variable and r['arithmetic']==a]
            xs=[r['value'] for r in part]
            for row,field in enumerate(('logical_qubits','full_toffoli')):
                axes[row,col].plot(xs,[r[field] for r in part],'-o',ms=3.4,lw=1.4,
                                   color=colors[a],label=a.title())
            if a=='gidney':
                axes[1,col].plot(xs,[r['nonlinear'] for r in part],'--s',ms=3,lw=1.1,
                                color='#68626c',label='Gidney CCX + AND')
        title={'w':r'Vary $w$; $F=w-3$, $k=5$, $P=7$',
               'k':r'Vary $k$; $w=10$, $F=P=7$',
               'P':r'Vary $P$; $w=10$, $F=7$, $k=5$'}[variable]
        axes[0,col].set_title(title,fontsize=9,pad=8)
        for row in range(2):
            axes[row,col].set_xlabel({'w':'Coordinate bits, w','k':'Computed bits per joint, k','P':'Slope precision, P'}[variable])
            axes[row,col].xaxis.set_major_locator(MaxNLocator(integer=True,nbins=5))
            axes[row,col].grid(axis='y',alpha=.22)
        axes[1,col].set_yscale('log')
    axes[0,0].set_ylabel('Logical qubits')
    axes[1,0].set_ylabel('Nonlinear gate counts (log scale)')
    handles,labels=axes[1,0].get_legend_handles_labels()
    fig.legend(handles,labels,loc='outside lower center',ncol=3,frameon=False,fontsize=8)
    fig.savefig(FIGURES/'resource_scaling.pdf')
    fig.savefig(FIGURES/'resource_scaling.png',dpi=180)
    plt.close(fig)

def physical(refs,path):
    if path: sys.path.insert(0,str(Path(path).resolve()))
    from qdk.estimator import LogicalCounts
    outputs=[]
    for physical_error in ('e3','e4'):
        for arithmetic,reference in refs.items():
            counts=dict(numQubits=reference['logical_qubits'],tCount=reference['t_count'],
                        measurementCount=reference['measurements'])
            params=dict(qubitParams={'name':'qubit_gate_ns_'+physical_error},
                        qecScheme={'name':'surface_code'},errorBudget=0.01)
            result=json.loads(LogicalCounts(counts).estimate(params).json)
            assert result['status']=='success'
            result['study']={'arithmetic':arithmetic,'w':10,'F':7,'k':5,'P':7,'p':0}
            outputs.append(result)
    metadata={'python':platform.python_version(),'qiskit':importlib.metadata.version('qiskit'),
              'qdk':importlib.metadata.version('qdk'),
              'scope':'One IK evaluation with terminal measurements; aggregate PSSPC logical-count model',
              'runs':outputs}
    (DATA/'surface_code_estimates.json').write_text(json.dumps(metadata,indent=2)+'\n',encoding='utf8')
    summaries=[]
    for result in outputs:
        phys=result['physicalCounts'];br=phys['breakdown'];lq=result['logicalQubit'];fac=result['tfactory']
        summaries.append(dict(arithmetic=result['study']['arithmetic'],
            physical_error=result['jobParams']['qubitParams']['oneQubitGateErrorRate'],
            input_qubits=result['logicalCounts']['numQubits'],layout_qubits=br['algorithmicLogicalQubits'],
            t_count=result['logicalCounts']['tCount'],measurements=result['logicalCounts']['measurementCount'],
            logical_cycles=br['logicalDepth'],distance=lq['codeDistance'],
            factories=br['numTfactories'],factory_rounds=fac['numRounds'],
            factory_distances='/'.join(map(str,fac['codeDistancePerRound'])),
            physical_algorithm=br['physicalQubitsForAlgorithm'],physical_factories=br['physicalQubitsForTfactories'],
            physical_total=phys['physicalQubits'],runtime_ms=phys['runtime']/1e6))
    with (DATA/'surface_code_summary.csv').open('w',newline='',encoding='utf8') as fp:
        writer=csv.DictWriter(fp,fieldnames=list(summaries[0]));writer.writeheader();writer.writerows(summaries)
    print(json.dumps(summaries,indent=2))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--logical-only',action='store_true')
    parser.add_argument('--estimator-path');args=parser.parse_args()
    DATA.mkdir(exist_ok=True);FIGURES.mkdir(exist_ok=True)
    rows,refs=logical();plot(rows)
    if not args.logical_only: physical(refs,args.estimator_path)
    print(f'Saved {len(rows)} logical-resource observations and scaling figure.')
