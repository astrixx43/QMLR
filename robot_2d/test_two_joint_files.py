"""Independent physical and numerical checks of both standalone circuits."""
import importlib
import math
import unittest

import numpy as np
from qiskit.quantum_info import Statevector


class StandaloneCircuitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modules = [importlib.import_module(name) for name in
                       ("ik_cartesian_2r", "ik_polar_2r")]

    def test_fk_is_correct_on_arbitrary_nonzero_position_inputs(self):
        for module in self.modules:
            with self.subTest(encoding=module.__name__):
                cfg = module.Config()
                rng = np.random.default_rng(31)
                data = rng.normal(size=1 << cfg.total_qubits) + 1j*rng.normal(size=1 << cfg.total_qubits)
                data /= np.linalg.norm(data)
                table = module.fk_table(cfg)
                basis = np.arange(len(data), dtype=np.uint64)
                angle = basis & (cfg.configurations - 1)
                position = basis >> cfg.angle_qubits
                destination = angle | ((position ^ table[angle]) << cfg.angle_qubits)
                expected = np.empty_like(data)
                expected[destination.astype(np.int64)] = data
                fk = module.lower_to_basis(module.build_fk(cfg))
                state = Statevector(data).evolve(fk)
                np.testing.assert_allclose(state.data, expected, atol=1e-9)
                np.testing.assert_allclose(state.evolve(fk.inverse()).data, data, atol=1e-9)

    def test_position_oracle_signs_and_angle_diffusion(self):
        for module in self.modules:
            with self.subTest(encoding=module.__name__):
                cfg = module.Config()
                data = np.full(1 << cfg.position_qubits, 1/math.sqrt(1 << cfg.position_qubits), dtype=complex)
                expected = data.copy()
                expected[module.marked_position_codes(cfg)] *= -1
                oracle = module.lower_to_basis(module.build_phase_oracle(cfg))
                np.testing.assert_allclose(Statevector(data).evolve(oracle).data, expected, atol=1e-9)
                rng = np.random.default_rng(32)
                angles = rng.normal(size=cfg.configurations) + 1j*rng.normal(size=cfg.configurations)
                angles /= np.linalg.norm(angles)
                diffuser = module.lower_to_basis(module.build_diffuser(cfg.angle_qubits))
                np.testing.assert_allclose(Statevector(angles).evolve(diffuser).data,
                                           2*angles.mean()-angles, atol=1e-9)

    def test_full_grover_circuit_and_position_projection(self):
        for module in self.modules:
            with self.subTest(encoding=module.__name__):
                cfg = module.Config()
                report, _, state = module.run_experiment(cfg, shots=128, timing_repeats=1)
                self.assertEqual(report["search"]["M"], 2)
                self.assertAlmostEqual(report["search"]["success_probability"], 121/128, delta=1e-9)
                self.assertEqual(report["resources"]["total_logical_qubits"], 14)
                self.assertEqual(state.data.nbytes, 262144)
                table = module.fk_table(cfg)
                target_code = int(table[module.solution_indices(cfg)[0]])
                amplitudes = state.data.reshape(-1, cfg.configurations)[target_code]
                conditional = np.abs(amplitudes)**2
                conditional /= conditional.sum()
                expected = np.zeros(cfg.configurations)
                expected[[4, 13]] = 0.5
                np.testing.assert_allclose(conditional, expected, atol=1e-9)
                for a in module.solution_indices(cfg):
                    self.assertLess(math.dist(module.forward_kinematics(*module.joint_angles(a,cfg)),
                                               cfg.target), 1e-12)

    def test_origin_boundary_and_missing_solution(self):
        for module in self.modules:
            with self.subTest(encoding=module.__name__):
                origin = module.Config(target=(0,0))
                self.assertEqual(len(module.solution_indices(origin)), 4)
                self.assertEqual(module.choose_iterations(origin), 1)
                unreachable = module.Config(target=(3,0))
                with self.assertRaisesRegex(ValueError, "No marked"):
                    module.choose_iterations(unreachable)
                for target in ((1,1),(2,0),(0,0),(3,0)):
                    for theta in module.classical_inverse_kinematics(target):
                        self.assertLess(math.dist(module.forward_kinematics(*theta),target), 1e-12)

    def test_polar_wrap_origin_and_actual_quantization(self):
        polar = self.modules[1]
        cfg = polar.Config()
        self.assertEqual(polar.encode_position((1, -1e-14),cfg),
                         polar.encode_position((1, 1e-14),cfg))
        self.assertEqual(polar.encode_position((0,0),cfg), 0)
        self.assertFalse(polar.valid_position_code(1 << cfg.position_widths[0],cfg))
        for a in range(cfg.configurations):
            position = polar.forward_kinematics(*polar.joint_angles(a,cfg))
            decoded = polar.decode_position(polar.encode_position(position,cfg),cfg)
            self.assertLessEqual(math.dist(position,decoded),cfg.error_bound+1e-12)
        self.assertAlmostEqual(math.dist((1,1),polar.decode_position(polar.encode_position((1,1),cfg),cfg)),
                               1.5-math.sqrt(2),places=12)

    def test_special_two_link_polar_identity(self):
        # This identity can support a cheaper future arithmetic oracle; neither
        # standalone lookup program claims to exploit it in its current gates.
        module = self.modules[1]
        cfg = module.Config(angle_bits=3)
        for a in range(cfg.configurations):
            theta1,theta2 = module.joint_angles(a,cfg)
            cosine = math.cos(theta2/2)
            radius = 2*abs(cosine)
            phi = theta1+theta2/2+(math.pi if cosine<0 else 0)
            predicted = (radius*math.cos(phi),radius*math.sin(phi))
            np.testing.assert_allclose(predicted,module.forward_kinematics(theta1,theta2),atol=1e-12)


if __name__ == "__main__":
    unittest.main(verbosity=2)
