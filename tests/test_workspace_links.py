"""Checks the Production, Mining Planning and Survey Data workspaces stay consistent.

Run with: python -m unittest tests.test_workspace_links
"""

import json
import unittest
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[1] / "is_production"
MODULE_DIR = APP_DIR / "production"
WORKSPACE_DIR = MODULE_DIR / "workspace"
WORKSPACES = ["production", "mining_planning", "survey_data"]
# v16 imports the module sidebar from here; the app-level workspace_sidebar/ folder is ignored
SIDEBAR_FILE = MODULE_DIR / "sidebar" / "production" / "production.json"
# pages of the engineering app that the Production sidebar links to
ENGINEERING_PAGES = {"daily-availability-and-utilization-dashboard", "adt-hourly-productivity"}

# forms where users enter data; their links end in " (Capture)"
CAPTURE = {
	"Monthly Production Planning",
	"Define Monthly Production",
	"Hourly Site Control",
	"Drilling Meter Planning",
	"Hourly Production",
	"Machine Availability Hourly",
	"Non-Production Worked Hours",
	"Pre-Use Hours",
	"Daily Diesel Sheet",
	"Hourly Drilling Report",
	"Survey",
	"Diesel Receipt",
	"Support Equipment",
	"Plant Breakdown or Maintenance",
	"Daily Lost Hours Recon",
	"Diesel Reconciliation",
	"Rental Equipment",
	"Mining Prospect",
	"Mining Prospect Checklist",
}
# filled by the scheduler or by other records, settings or lookup lists: not capture points
NOT_CAPTURE = {
	"Production Efficiency",
	"Breakdown History",
	"Production Notification Group",
	"Production Dashboard Setup",
	"Tub Factor",
	"Hauling Distance Meter",
	"Mining Prospect Scoring Settings",
}


def load(name):
	return json.loads((WORKSPACE_DIR / name / f"{name}.json").read_text())


def content(doc):
	return json.loads(doc["content"])


def cards(doc):
	"""Return {card label: (link_count, [link labels])} in file order."""
	out = {}
	current = None
	for entry in doc["links"]:
		if entry["type"] == "Card Break":
			current = entry["label"]
			out[current] = (entry["link_count"], [])
		else:
			out[current][1].append(entry["label"])
	return out


class TestWorkspaceLinks(unittest.TestCase):
	def test_links_start_with_a_card(self):
		# links above the first card break belong to no card and never show
		for name in WORKSPACES:
			with self.subTest(workspace=name):
				self.assertEqual(load(name)["links"][0]["type"], "Card Break")

	def test_card_link_count_matches_links(self):
		# a link_count lower than the links in the card hides the last links
		for name in WORKSPACES:
			for label, (count, links) in cards(load(name)).items():
				with self.subTest(workspace=name, card=label):
					self.assertEqual(count, len(links))

	def test_every_card_is_on_the_page(self):
		for name in WORKSPACES:
			doc = load(name)
			placed = {b["data"]["card_name"] for b in content(doc) if b["type"] == "card"}
			with self.subTest(workspace=name):
				self.assertEqual(placed, set(cards(doc)))

	def test_every_shortcut_block_has_a_shortcut(self):
		for name in WORKSPACES:
			doc = load(name)
			shortcuts = {s["label"] for s in doc["shortcuts"]}
			blocks = {b["data"]["shortcut_name"] for b in content(doc) if b["type"] == "shortcut"}
			with self.subTest(workspace=name):
				self.assertEqual(blocks - shortcuts, set())

	def test_capture_points_are_labelled(self):
		for name in WORKSPACES:
			for entry in load(name)["links"]:
				if entry["type"] != "Link" or entry["link_type"] != "DocType":
					continue
				with self.subTest(workspace=name, link=entry["label"]):
					if entry["link_to"] in CAPTURE:
						self.assertTrue(entry["label"].endswith(" (Capture)"))
					elif entry["link_to"] in NOT_CAPTURE:
						self.assertNotIn("(Capture)", entry["label"])

	def test_production_cards_shortest_first(self):
		# cards sit in pairs, shortest at the top, so left and right stay about the same length
		doc = load("production")
		sizes = {label: count for label, (count, _links) in cards(doc).items()}
		blocks = [b["data"] for b in content(doc) if b["type"] == "card"]
		lengths = [sizes[b["card_name"]] for b in blocks]
		self.assertEqual(lengths, sorted(lengths))
		self.assertTrue(all(b["col"] == 6 for b in blocks))

	def test_production_card_rows_have_spacers(self):
		# two cards, then a spacer: rows stay aligned even when cards differ in length
		kinds = [b["type"] for b in content(load("production")) if b["type"] in ("card", "spacer")]
		first = kinds.index("card")
		rows = "".join("c" if kind == "card" else "|" for kind in kinds[first:]).split("|")
		self.assertTrue(all(row == "cc" for row in rows[:-1]), rows)
		self.assertIn(rows[-1], ("c", "cc"))

	def test_production_shortcuts_same_width(self):
		widths = {b["data"]["col"] for b in content(load("production")) if b["type"] == "shortcut"}
		self.assertEqual(widths, {6})

	def test_production_card_links_longest_label_first(self):
		for label, (_count, links) in cards(load("production")).items():
			lengths = [len(link) for link in links]
			with self.subTest(card=label):
				self.assertEqual(lengths, sorted(lengths, reverse=True))


class TestSidebar(unittest.TestCase):
	def setUp(self):
		self.items = json.loads(SIDEBAR_FILE.read_text())["items"]

	def test_page_items_point_at_existing_pages(self):
		pages = {
			json.loads(p.read_text())["name"]
			for p in APP_DIR.glob("*/page/*/*.json")
			if p.parent.name == p.stem
		}
		for item in self.items:
			if item["link_type"] == "Page":
				with self.subTest(item=item["label"]):
					self.assertIn(item["link_to"], pages | ENGINEERING_PAGES)

	def test_workspace_items_point_at_workspaces(self):
		titles = {load(name)["name"] for name in WORKSPACES}
		for item in self.items:
			if item["link_type"] == "Workspace":
				with self.subTest(item=item["label"]):
					self.assertIn(item["link_to"], titles)

	def test_dashboards_are_in_the_sidebar(self):
		targets = {item["link_to"] for item in self.items}
		for page in (
			"production-dashboard",
			"daily-availability-and-utilization-dashboard",
			"hourly-productivity-analysis",
			"adt-hourly-productivity",
			"ceo-dashboard-1",
			"hourly-dashboard",
			"site-volume-graphs",
			"hourly-productivity-summary",
			"hauling-distance",
			"bell-data-health",
		):
			with self.subTest(page=page):
				self.assertIn(page, targets)


if __name__ == "__main__":
	unittest.main()
