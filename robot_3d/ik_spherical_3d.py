"""Run 3D FK/Grover IK using the 3D counterpart of polar coordinates.

Registers hold radius r, cyclic azimuth phi, and inclination chi from +z.
Unlike 2D polar coordinates, two angular quantities are needed in 3D. They
describe endpoint position, not extra joint DOFs. The origin/poles have
canonical labels, and the oracle compares decoded Cartesian Euclidean error.

Run: python ik_spherical_3d.py
Panda: python ik_spherical_3d.py --robot-file robots/franka_panda.json
Small full circuit: python ik_spherical_3d.py --azimuth-bits 2 --inclination-bits 2 --simulator qiskit
"""
from quantum_ik_3d import main

if __name__ == "__main__":
    main(default_coordinates="spherical")
