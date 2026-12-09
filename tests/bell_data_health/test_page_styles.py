"""Bell Data Health page: no CSS in the JS, and every class it uses is defined.

Run from the repo root: python -m unittest discover -s tests/bell_data_health
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE_JS = ROOT / "is_production/production/page/bell_data_health/bell_data_health.js"
CSS = ROOT / "is_production/public/css/dashboards.css"
HOOKS = ROOT / "is_production/hooks.py"
# Classes the JS uses only as hooks for selection, with nothing to style.
HOOK_ONLY = {"bdh-issue-box", "bdh-what"}


class PageStyleTests(unittest.TestCase):
	def setUp(self):
		self.js = PAGE_JS.read_text()
		self.css = CSS.read_text()

	def test_no_css_in_js(self):
		for pattern in (r"style\s*=", r"\.css\(", r"\.style\.", r"<style"):
			self.assertIsNone(re.search(pattern, self.js), f"page JS contains {pattern!r}")

	def test_every_page_class_is_defined_in_dashboards_css(self):
		used = set(re.findall(r"(?<![-\w])((?:bdh|isd-dashboard)-[a-z0-9-]+)", self.js)) | {"bdh", "isd-dashboard"}
		# Status and severity classes are built from keys, e.g. `bdh-status-${status}`.
		used = {c for c in used if not c.endswith("-")}
		used |= {f"bdh-status-{s}" for s in ("good", "warning", "serious", "critical")}
		used |= {f"bdh-issue-{s}" for s in ("critical", "serious", "warning")}
		defined = set(re.findall(r"\.((?:bdh|isd-dashboard)[a-z0-9-]*)", self.css))
		self.assertEqual(sorted(used - defined - HOOK_ONLY), [])

	def test_chart_colours_come_from_css_variables(self):
		for var in ("--bdh-paper", "--bdh-iot"):
			self.assertIn(f"{var}:", self.css)
			self.assertIn(var, self.js)
		self.assertIsNone(re.search(r"#[0-9a-fA-F]{6}", self.js), "colour literal in page JS")

	def test_dashboards_css_braces_balance(self):
		# An unclosed block swallows every rule after it (the page's section is at the end).
		depth = 0
		for ch in re.sub(r"/\*.*?\*/", "", self.css, flags=re.S):
			depth += ch == "{"
			depth -= ch == "}"
			self.assertGreaterEqual(depth, 0)
		self.assertEqual(depth, 0)

	def test_dashboards_css_is_loaded_app_wide(self):
		self.assertIn("/assets/is_production/css/dashboards.css", HOOKS.read_text())


if __name__ == "__main__":
	unittest.main()
