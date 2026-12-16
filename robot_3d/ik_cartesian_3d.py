"""Run 3D FK/Grover IK with the endpoint stored as three binary coordinates.

Each of x, y and z is a biased signed fixed-point value. The shared engine
constructs the actual reversible FK, position phase oracle and angle diffuser.
Keeping one engine ensures identical geometry and search semantics for both
encodings. See quantum_ik_3d.py for the well-commented circuit implementation.

Run: python ik_cartesian_3d.py
N links: python ik_cartesian_3d.py --joints 4
Panda: python ik_cartesian_3d.py --robot-file robots/franka_panda.json
"""
from quantum_ik_3d import main

if __name__ == "__main__":
    main(default_coordinates="cartesian")
