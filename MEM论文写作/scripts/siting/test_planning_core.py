"""Independent tests for the RECONSTRUCTED core, not original experiment tests.

Run with the project interpreter and -I; imports use an explicit file path.
"""
import importlib.util
import itertools
from pathlib import Path
import unittest

import numpy as np

spec = importlib.util.spec_from_file_location('planning_core', Path(__file__).with_name('planning_core.py'))
core = importlib.util.module_from_spec(spec)
spec.loader.exec_module(core)


class TopsisTests(unittest.TestCase):
    def test_integer_constant_and_cost_direction(self):
        result = core.topsis([[1, 9, 4], [3, 5, 4]], [1, 1, 10], [True, False, True])
        np.testing.assert_allclose(result['scores'], [0, 1])
        self.assertEqual(result['constant_columns'], [2])
        self.assertEqual(result['normalized_weights'].dtype, np.dtype(float))

    def test_known_middle_score_and_scaling(self):
        matrix = np.array([[0, 0], [1, 1], [2, 2]])
        first = core.topsis(matrix, [2, 3], [True, True])
        np.testing.assert_allclose(first['scores'], [0, .5, 1])
        second = core.topsis(matrix * 100, [200, 300], [True, True])
        np.testing.assert_allclose(first['scores'], second['scores'])

    def test_ties_and_zero_weight_discrimination(self):
        for matrix, weights in [([[2, 2], [2, 2]], [1, 1]),
                                ([[1, 0], [1, 5]], [1, 0]),
                                ([[0, 1], [1, 0]], [1, 1])]:
            np.testing.assert_allclose(core.topsis(matrix, weights, [True, True])['scores'], [.5, .5])

    def test_extreme_finite_values(self):
        np.testing.assert_allclose(core.normalize_weights([1e308, 1e308]), [.5, .5])
        np.testing.assert_allclose(core.topsis([[-1e308], [1e308]], [1], [True])['scores'], [0, 1])

    def test_invalid(self):
        for weights in [[], [0, 0], [-1, 2], [np.inf], [np.nan], [[1]], [1j]]:
            with self.subTest(weights=weights), self.assertRaises(ValueError):
                core.normalize_weights(weights)
        for matrix, weights, flags in [([], [1], [True]), ([[]], [], []),
                ([[np.nan]], [1], [True]), ([[1]], [1, 2], [True]),
                ([[1]], [1], [1]), ([[1]], [1], []), ([[1j]], [1], [True])]:
            with self.subTest(matrix=matrix), self.assertRaises(ValueError):
                core.topsis(matrix, weights, flags)


class AllocationTests(unittest.TestCase):
    def check_valid(self, result, demand, capacity):
        flows = result['flows_kwh']
        self.assertTrue(np.all(flows >= -1e-8))
        self.assertTrue(np.all(flows.sum(axis=1) <= np.array(demand) + 1e-7))
        self.assertTrue(np.all(flows.sum(axis=0) <= np.array(capacity) + 1e-7))
        np.testing.assert_allclose(flows.sum(axis=1) + result['unserved_kwh'], demand, atol=1e-7)
        self.assertLessEqual(result['capacity_violation_kwh'], 1e-7)
        self.assertLessEqual(result['demand_violation_kwh'], 1e-7)

    def test_competing_sites_cannot_double_count(self):
        result = core.allocate([10], [[1, 2]], [10, 10], 2)
        self.assertAlmostEqual(result['served_kwh'], 10)
        np.testing.assert_allclose(result['flows_kwh'], [[10, 0]])
        self.check_valid(result, [10], [10, 10])

    def test_capacity_shortfall_and_actual_distance(self):
        result = core.allocate([8, 8], [[2], [5]], [10], 5)
        np.testing.assert_allclose(result['flows_kwh'], [[8], [2]])
        np.testing.assert_allclose(result['unserved_kwh'], [0, 6])
        self.assertAlmostEqual(result['served_mean_distance_km'], 2.6)
        self.assertAlmostEqual(result['served_fraction'], 10 / 16)
        self.check_valid(result, [8, 8], [10])

    def test_service_has_priority_over_distance(self):
        result = core.allocate([1, 1], [[0, 100], [1, 101]], [1, 1], 100)
        np.testing.assert_allclose(result['flows_kwh'], [[0, 1], [1, 0]])
        self.assertAlmostEqual(result['served_kwh'], 2)
        self.assertAlmostEqual(result['served_mean_distance_km'], 50.5)

    def test_small_integer_lp_against_exhaustive_oracle(self):
        # Integral transport polytopes attain an integer optimum. Enumerate all
        # feasible integer assignments, independently of either LP formulation.
        distances = np.array([[1, 3], [2, 1]])
        for demand, capacity, radius in itertools.product(
                ([1, 2], [2, 2]), ([1, 1], [2, 1]), (1, 2, 3)):
            best = None
            for entries in itertools.product(range(3), repeat=4):
                candidate = np.array(entries).reshape(2, 2)
                if (np.any(candidate.sum(axis=1) > demand)
                        or np.any(candidate.sum(axis=0) > capacity)
                        or np.any(candidate[distances > radius] != 0)):
                    continue
                objective = (-candidate.sum(), (candidate * distances).sum())
                if best is None or objective < best:
                    best = objective
            actual = core.allocate(demand, distances, capacity, radius)
            self.assertAlmostEqual(actual['served_kwh'], -best[0])
            self.assertAlmostEqual(float((actual['flows_kwh'] * distances).sum()), best[1])
            self.check_valid(actual, demand, capacity)

    def test_zero_no_edges_and_empty_shapes(self):
        for demand, distances, capacity, radius in [([0], [[0]], [1], 0),
                ([1], [[2]], [1], 1), ([1], [[0]], [0], 0),
                ([], np.empty((0, 1)), [1], 1), ([1], np.empty((1, 0)), [], 1)]:
            result = core.allocate(demand, distances, capacity, radius)
            self.assertEqual(result['served_kwh'], 0)
            self.assertIsNone(result['served_mean_distance_km'])
            np.testing.assert_allclose(result['unserved_kwh'], demand)

    def test_invalid(self):
        for args in [([-1], [[1]], [1], 1), ([1], [[-1]], [1], 1),
                ([1], [[1]], [-1], 1), ([1], [[1]], [1], -1),
                ([1], [[1]], [1], np.inf), ([np.nan], [[1]], [1], 1),
                ([1], [[np.inf]], [1], 1), ([1], [[1]], [np.inf], 1),
                ([1], [1], [1], 1), ([1], [[1, 2]], [1], 1)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                core.allocate(*args)


class PileTests(unittest.TestCase):
    def test_week_units_round_up_and_unselected(self):
        result = core.size_piles([3850, 3850, 0], [True, False, True], 168, 100, 1, 10)
        np.testing.assert_array_equal(result, [6, 0, 1])
        self.assertEqual(result.dtype.kind, 'i')
        np.testing.assert_array_equal(core.size_piles([700], [True], 168, 100, 0, 10), [1])
        np.testing.assert_array_equal(core.size_piles([100], [True], 24, 100, 0, 10), [1])

    def test_cap_retains_unserved_energy(self):
        piles = core.size_piles([3850, 3850], [True, True], 168, 100, 1, [5, 6])
        np.testing.assert_array_equal(piles, [5, 6])
        result = core.allocate([3850, 3850], [[0, 2], [2, 0]], piles * 7 * 100, 1)
        np.testing.assert_allclose(result['unserved_kwh'], [350, 0])

    def test_invalid(self):
        valid = [[100], [True], 168, 100, 1, 10]
        for position, bad in [(0, [-1]), (0, [np.inf]), (1, [1]), (1, []),
                (2, 0), (2, -1), (2, np.nan), (3, 0), (3, -1),
                (4, 1.5), (4, -1), (5, 0), (5, 2.5), (5, [2, 3]),
                (5, np.inf), (5, [[10]])]:
            args = valid.copy()
            args[position] = bad
            with self.subTest(position=position, bad=bad), self.assertRaises(ValueError):
                core.size_piles(*args)


if __name__ == '__main__':
    unittest.main(verbosity=2)
