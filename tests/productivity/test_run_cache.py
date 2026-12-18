"""The Productivity report's run cache: same results, fewer calls, nothing kept between runs.

Run with: python -m unittest tests.productivity.test_run_cache
"""

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest import mock

REPORT_PY = (
	Path(__file__).resolve().parents[2]
	/ "is_production"
	/ "production"
	/ "report"
	/ "productivity"
	/ "productivity.py"
)


class _Dict(dict):
	__getattr__ = dict.get

	def __setattr__(self, key, value):
		self[key] = value


def load_report():
	frappe = mock.MagicMock()
	frappe._dict = _Dict
	modules = {"frappe": frappe, "frappe.utils": mock.MagicMock()}
	with mock.patch.dict(sys.modules, modules):
		spec = importlib.util.spec_from_file_location("productivity_under_test", REPORT_PY)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
	return module


P = load_report()


class TestRunCache(unittest.TestCase):
	def make(self):
		calls = []

		def work(filters):
			calls.append(dict(filters))
			filters["seen"] = True
			return {"rows": [{"site": filters.get("site")}]}

		return P._productivity_cached("work", work), calls

	def run_in_report(self, fn):
		P._productivity_run_cache = {}
		try:
			return fn()
		finally:
			P._productivity_run_cache = None

	def test_outside_a_run_every_call_goes_through(self):
		cached, calls = self.make()
		cached({"site": "A"})
		cached({"site": "A"})
		self.assertEqual(len(calls), 2)

	def test_same_arguments_worked_out_once_per_run(self):
		cached, calls = self.make()

		def run():
			return [cached({"site": "A"}), cached({"site": "A"}), cached({"site": "B"})]

		results = self.run_in_report(run)
		self.assertEqual(len(calls), 2)
		self.assertEqual(results[0], results[1])
		self.assertEqual(results[2], {"rows": [{"site": "B"}]})

	def test_cached_results_are_copies(self):
		cached, _calls = self.make()

		def run():
			first = cached({"site": "A"})
			first["rows"][0]["site"] = "changed"
			return cached({"site": "A"})

		self.assertEqual(self.run_in_report(run), {"rows": [{"site": "A"}]})

	def test_a_hit_leaves_the_filters_as_the_first_call_did(self):
		cached, _calls = self.make()

		def run():
			cached({"site": "A"})
			again = {"site": "A"}
			cached(again)
			return again

		self.assertEqual(self.run_in_report(run), {"site": "A", "seen": True})

	def test_arguments_that_are_not_json_are_not_cached(self):
		calls = []
		cached = P._productivity_cached("work", lambda x: calls.append(x) or 1)
		self.run_in_report(lambda: [cached(object()), cached(object())])
		self.assertEqual(len(calls), 2)

	def test_execute_opens_and_clears_the_cache(self):
		seen = []
		with mock.patch.object(
			P, "_productivity_execute_before_run_cache", lambda f: seen.append(P._productivity_run_cache)
		):
			P.execute({"site": "A"})
		self.assertEqual(seen, [{}])
		self.assertIsNone(P._productivity_run_cache)

	def test_cache_cleared_after_an_error(self):
		def boom(_filters):
			raise ValueError("boom")

		with (
			mock.patch.object(P, "_productivity_execute_before_run_cache", boom),
			self.assertRaises(ValueError),
		):
			P.execute({})
		self.assertIsNone(P._productivity_run_cache)

	def test_slow_parts_are_cached(self):
		for name in (
			"_productivity_execute_before_monthly_plans",
			"_productivity_material_output_map",
			"_productivity_build_area_maps",
			"_productivity_execute_before_excavator_detail_v71",
		):
			with self.subTest(name=name):
				self.assertTrue(hasattr(getattr(P, name), "__wrapped__"))


if __name__ == "__main__":
	unittest.main()
