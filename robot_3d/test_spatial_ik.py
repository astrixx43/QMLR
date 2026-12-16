"""Geometry, encoding and coherent circuit checks for the spatial extension."""
import math
from pathlib import Path
import unittest

import numpy as np
from qiskit.quantum_info import Statevector

from robot_models import RobotSpec, fixed_transform, rotation
from quantum_ik_3d import (
    Problem, FKGraphState, build_fk, build_position_oracle, build_diffusion,
    build_circuit, lower_to_basis, simulate, choose_iterations,
)


class SpatialGeometryTests(unittest.TestCase):
    def test_base_yaw_and_relative_upper_pitch(self):
        robot=RobotSpec.unit_arm(3)
        np.testing.assert_allclose(robot.fk((0,math.pi/2,0)),(2,0,1),atol=1e-12)
        np.testing.assert_allclose(robot.fk((math.pi/2,math.pi/2,0)),(0,2,1),atol=1e-12)
        np.testing.assert_allclose(robot.fk((0,math.pi/2,math.pi/2)),(1,0,0),atol=1e-12)
        np.testing.assert_allclose(robot.fk((math.pi,0,0)),(0,0,3),atol=1e-12)
        rng=np.random.default_rng(23)
        for q in rng.uniform(-7,7,(12,3)):
            points=robot.frame_points(q)
            np.testing.assert_allclose(np.linalg.norm(np.diff(points[:4],axis=0),axis=1),1,atol=1e-12)
            np.testing.assert_allclose(points[-1],robot.fk(q),atol=1e-12)
            np.testing.assert_allclose(robot.fk(q+2*math.pi),robot.fk(q),atol=1e-12)
        cloud=robot.fk(rng.uniform(0,2*math.pi,(100,3)))
        self.assertEqual(np.linalg.matrix_rank(cloud-cloud.mean(axis=0)),3)

    def test_dh_matches_independent_elementary_transforms(self):
        rng=np.random.default_rng(24)
        rows=((.3,.2,90,11),(.5,-.1,-90,-17),(.2,.4,30,22))
        for convention in ("standard","modified"):
            robot=RobotSpec(kind="dh",rows=rows,convention=convention,
                            base_xyz=(.1,-.2,.3),base_rpy_deg=(10,20,30),
                            tool_xyz=(.02,.03,.04),tool_rpy_deg=(15,-25,35))
            poses=rng.uniform(-3,3,(10,3))
            for q,actual in zip(poses,robot.transforms(poses)):
                t=fixed_transform(robot.base_xyz,robot.base_rpy_deg)
                for theta,(a,d,alpha,offset) in zip(q,rows):
                    rz=np.eye(4); rz[:3,:3]=rotation("z",theta+math.radians(offset))
                    rx=np.eye(4); rx[:3,:3]=rotation("x",math.radians(alpha))
                    tx=np.eye(4); tx[0,3]=a
                    tz=np.eye(4); tz[2,3]=d
                    t=t@(tx@rx@rz@tz if convention=="modified" else rz@tz@tx@rx)
                expected=t@fixed_transform(robot.tool_xyz,robot.tool_rpy_deg)
                np.testing.assert_allclose(actual,expected,atol=1e-12)
                np.testing.assert_allclose(actual[:3,:3].T@actual[:3,:3],np.eye(3),atol=1e-12)
                self.assertAlmostEqual(np.linalg.det(actual[:3,:3]),1)
                self.assertLessEqual(np.linalg.norm(actual[:3,3]),robot.position_bound+1e-12)

    def test_panda_nominal_offsets_and_generic_loading(self):
        file=Path(__file__).resolve().parent/"robots"/"franka_panda.json"
        robot=RobotSpec.from_file(file)
        self.assertEqual(robot.n_joints,7)
        # From its signed modified-DH offsets and downward-facing tool at q=0:
        # z=.333+.316+.384-.107-.103=.823; x=.0825-.0825+.088=.088.
        np.testing.assert_allclose(robot.fk(np.zeros(7)),(.088,0,.823),atol=1e-12)
        q=np.array([0,-.3,0,-2.2,0,2,math.pi/4])
        np.testing.assert_allclose(robot.frame_points(q)[-1],robot.fk(q),atol=1e-12)
        np.testing.assert_allclose(robot.fk(q+2*math.pi),robot.fk(q),atol=1e-12)
        with self.assertRaisesRegex(ValueError,"Unknown robot fields"):
            RobotSpec.from_dict({"kind":"yaw_pitch","lengths":[1,1],"typo":1})


class SpatialEncodingTests(unittest.TestCase):
    def test_cartesian_and_spherical_rounding_bounds(self):
        rng=np.random.default_rng(25)
        robot=RobotSpec.unit_arm(4)
        points=robot.fk(rng.uniform(0,2*math.pi,(150,4)))
        for encoding in ("cartesian","spherical"):
            problem=Problem(robot=robot,coordinates=encoding,fraction_bits=3)
            codes=problem.encode_positions(points)
            error=np.linalg.norm(points-problem.decode_positions(codes),axis=1)
            self.assertLessEqual(float(error.max()),problem.quantization_error_bound+1e-12)
            self.assertTrue(np.all((codes>=0)&(codes<(1<<problem.n_position))))

    def test_spherical_origin_poles_wrap_and_invalid_labels(self):
        p=Problem(coordinates="spherical",azimuth_bits_override=2,inclination_bits_override=2,fraction_bits=1)
        positions=np.array([[0,0,0],[0,0,2],[0,0,-2],[1,1e-14,0],[1,-1e-14,0]])
        codes=p.encode_positions(positions)
        self.assertEqual(int(codes[0]),0)
        r,phi,chi=p._unpack(codes)
        np.testing.assert_equal(phi[:3],0)
        np.testing.assert_equal(chi[:3],[0,0,4])
        self.assertEqual(codes[3],codes[4])
        np.testing.assert_allclose(p.decode_positions(codes)[:3],positions[:3],atol=1e-12)
        origin=Problem(coordinates="spherical",target=(0,0,0),tolerance=10,
                       azimuth_bits_override=2,inclination_bits_override=2)
        self.assertTrue(origin.accepts(0))
        self.assertFalse(origin.accepts(int(origin._pack([0,1,0]))))
        self.assertFalse(origin.accepts(int(origin._pack([1,1,4]))))
        self.assertFalse(origin.accepts(int(origin._pack([1,0,5]))))
        self.assertFalse(origin.accepts(-1))
        self.assertFalse(origin.accepts(1<<origin.n_position))

    def test_position_oracle_region_matches_exhaustive_predicate(self):
        for encoding in ("cartesian","spherical"):
            for target in ((1,0,1),(0,0,0),(.4,-.2,.3)):
                p=Problem(coordinates=encoding,fraction_bits=0,target=target,tolerance=.7,
                          azimuth_bits_override=2,inclination_bits_override=1)
                exhaustive=set(np.flatnonzero(p.accepts_codes(np.arange(1<<p.n_position))).tolist())
                self.assertEqual(set(p.marked_positions()),exhaustive)


class SpatialCircuitTests(unittest.TestCase):
    def test_fk_full_xor_unitary_and_inverse_for_both_encodings(self):
        rng=np.random.default_rng(26)
        for encoding in ("cartesian","spherical"):
            p=Problem(angle_bits=1,fraction_bits=0,target=(0,0,2),coordinates=encoding,
                      azimuth_bits_override=2,inclination_bits_override=1)
            data=rng.normal(size=1<<p.n_qubits)+1j*rng.normal(size=1<<p.n_qubits)
            data/=np.linalg.norm(data)
            basis=np.arange(len(data),dtype=np.int64)
            angles=basis&(p.n_configurations-1)
            positions=basis>>p.n_angle
            destination=angles|((positions^p.lookup[angles])<<p.n_angle)
            expected=np.empty_like(data); expected[destination]=data
            fk=lower_to_basis(build_fk(p))
            actual=Statevector(data).evolve(fk)
            np.testing.assert_allclose(actual.data,expected,atol=1e-9)
            np.testing.assert_allclose(actual.evolve(fk.inverse()).data,data,atol=1e-9)

    def test_phase_oracle_and_diffuser(self):
        p=Problem(fraction_bits=0)
        vector=np.full(1<<p.n_position,1/math.sqrt(1<<p.n_position),dtype=complex)
        expected=vector.copy(); expected[p.marked_positions()]*=-1
        np.testing.assert_allclose(Statevector(vector).evolve(lower_to_basis(build_position_oracle(p))).data,expected,atol=1e-9)
        rng=np.random.default_rng(27)
        a=rng.normal(size=p.n_configurations)+1j*rng.normal(size=p.n_configurations); a/=np.linalg.norm(a)
        np.testing.assert_allclose(Statevector(a).evolve(lower_to_basis(build_diffusion(p.n_angle))).data,2*a.mean()-a,atol=1e-9)

    def test_compressed_full_circuit_and_position_projection(self):
        cases=[Problem(fraction_bits=0),
               Problem(coordinates="spherical",azimuth_bits_override=2,inclination_bits_override=2),
               Problem(robot=RobotSpec.unit_arm(3),angle_bits=1,fraction_bits=0),
               Problem(fraction_bits=0,target=(0,0,0))]
        for p in cases:
            compressed,report=simulate(p,shots=32)
            full,full_report=simulate(p,shots=32,backend="qiskit")
            self.assertIsInstance(compressed,FKGraphState)
            np.testing.assert_allclose(compressed.to_statevector().data,full.data,atol=1e-9)
            circuit=lower_to_basis(build_circuit(p,report["iterations"],measure=False))
            np.testing.assert_allclose(Statevector.from_instruction(circuit).data,full.data,atol=1e-9)
            for step in full_report["history"]:
                self.assertAlmostEqual(step["simulated_success"],step["theoretical_success"],delta=1e-9)
            code=p.position_code(p.solutions()[0])
            amplitude=full.data.reshape(-1,p.n_configurations)[code]
            projected=np.abs(amplitude)**2; projected/=projected.sum()
            np.testing.assert_allclose(projected,compressed.conditional_angles(code),atol=1e-9)
        self.assertEqual(simulate(Problem(),shots=16)[1]["M"],2)
        self.assertAlmostEqual(simulate(Problem(),shots=16)[1]["success_probability"],121/128)

    def test_panda_search_geometry_and_limits(self):
        robot=RobotSpec.from_file(Path(__file__).resolve().parent/"robots"/"franka_panda.json")
        for encoding in ("cartesian","spherical"):
            p=Problem(robot=robot,fraction_bits=4,coordinates=encoding)
            _,report=simulate(p,shots=32,max_reported_solutions=4)
            self.assertEqual(report["n_joints"],7)
            self.assertEqual(report["N_configurations"],16384)
            self.assertGreater(report["M"],0)
            self.assertLessEqual(report["verified_accepted_probability"],report["success_probability"]+1e-12)
            if encoding=="spherical":
                # The coarse position rounding admits eight false positives
                # near the 0.1 m boundary, exposed by independent true FK.
                self.assertEqual(report["marked_false_positive_count"],8)
            for step in report["history"]:
                self.assertAlmostEqual(step["simulated_success"],step["theoretical_success"],delta=1e-10)
            self.assertLessEqual(report["actual_max_fk_encoding_error"],p.quantization_error_bound+1e-12)
            with self.assertRaisesRegex(ValueError,"20 qubits"):
                simulate(p,backend="qiskit")
        with self.assertRaisesRegex(ValueError,"No marked"):
            choose_iterations(Problem(target=(5,0,0)))
        with self.assertRaisesRegex(ValueError,"limit"):
            simulate(Problem(robot=RobotSpec.unit_arm(30)))
        with self.assertRaisesRegex(ValueError,"candidate limit"):
            Problem(tolerance=10,max_oracle_candidates=1).marked_positions()


if __name__ == "__main__": unittest.main(verbosity=2)
