"""Bell Data Health page: no CSS in the JS, and every class it uses is defined.

Run from the repo root: python -m unittest discover -s tests/bell_data_health
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PAGE_JS = ROOT / "is_production/production/page/bell_data_health/bell_data_health.js"
DASHBOARDS_CSS = ROOT / "is_production/public/css/dashboards.css"
SECTION_TITLE = "Bell Data Health page"
HOOKS = ROOT / "is_production/hooks.py"
# Classes the JS uses only as hooks for selection, with nothing to style.
HOOK_ONLY = {"bdh-issue-box", "bdh-what", "bdh-chart"}


def page_section(css):
	"""The Bell Data Health section of dashboards.css: from its banner to the next one."""
	start = css.index("/* =", css.index(SECTION_TITLE) - 80)
	after_banner = css.index("*/", start) + 2
	end = css.find("/* ====", after_banner)
	return css[after_banner:end if end != -1 else len(css)]


def braces_balance(css):
	depth = 0
	for ch in re.sub(r"/\*.*?\*/", "", css, flags=re.S):
		depth += ch == "{"
		depth -= ch == "}"
		if depth < 0:
			return False
	return depth == 0


class PageStyleTests(unittest.TestCase):
	def setUp(self):
		self.js = PAGE_JS.read_text()
		self.dashboards = DASHBOARDS_CSS.read_text()
		self.css = page_section(self.dashboards)

	def test_no_css_in_js(self):
		for pattern in (r"style\s*=", r"\.css\(", r"\.style\.", r"<style"):
			self.assertIsNone(re.search(pattern, self.js), f"page JS contains {pattern!r}")
		self.assertIsNone(re.search(r"#[0-9a-fA-F]{6}\b", self.js), "colour literal in page JS")

	def test_every_page_class_is_defined(self):
		used = set(re.findall(r"(?<![-\w])(bdh(?:-[a-z0-9]+)+)", self.js)) | {"bdh"}
		used |= {f"bdh-s-{s}" for s in ("good", "warning", "serious", "critical")}  # built as `bdh-s-${status}`
		used = {c for c in used if c != "bdh-s"}
		defined = set(re.findall(r"\.(bdh[a-z0-9-]*)", self.css))
		self.assertEqual(sorted(used - defined - HOOK_ONLY), [])

	def test_page_css_is_scoped(self):
		for selector in re.findall(r"(?m)^\s*([^@\s/{}][^{}]*)\{", re.sub(r"/\*.*?\*/", "", self.css, flags=re.S)):
			for part in selector.split(","):
				self.assertTrue(part.strip().startswith((".bdh", ":root")), f"unscoped selector {part.strip()!r}")

	def test_chart_colours_come_from_css_variables(self):
		for var in ("--bdh-paper", "--bdh-iot"):
			self.assertIn(f"{var}:", self.css)
			self.assertIn(var, self.js)

	def test_styles_are_in_dashboards_css(self):
		# All app CSS lives in dashboards.css, which hooks.py loads app-wide.
		self.assertIn("/assets/is_production/css/dashboards.css", HOOKS.read_text())
		self.assertEqual(sorted(p.name for p in DASHBOARDS_CSS.parent.glob("*.css")), ["dashboards.css"])
		self.assertIn(".bdh-tile", self.css)

	def test_css_braces_balance(self):
		# An unclosed block swallows every rule after it.
		self.assertTrue(braces_balance(self.css))
		self.assertTrue(braces_balance(self.dashboards))


if __name__ == "__main__":
	unittest.main()
