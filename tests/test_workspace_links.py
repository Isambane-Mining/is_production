"""Checks the Production, Mining Planning and Survey Data workspaces stay consistent.

Run with: python -m unittest tests.test_workspace_links
"""

import html
import json
import re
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
	"Hourly Site Control",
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


def sections(doc, size="h2"):
	"""Return {title: [blocks under it]} in page order: h2 for the sections, h3 for the topics in them."""
	out = {}
	for b in content(doc):
		text = b["data"].get("text", "")
		if b["type"] == "header" and f'class="{size}"' in text:
			out[html.unescape(re.sub(r"<[^>]+>", "", text))] = []
		elif b["type"] == "header" and 'class="h2"' in text:
			out[None] = []
		elif out:
			out[list(out)[-1]].append(b)
	out.pop(None, None)
	return out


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

	def test_production_sections(self):
		doc = load("production")
		self.assertEqual(list(sections(doc)), ["Capture", "Reports & Dashboards", "Settings & Retired"])
		# Frappe's own Custom Documents/Reports cards would add a fourth section at the bottom
		self.assertEqual(doc["hide_custom"], 1)
		self.assertEqual(
			list(sections(doc, "h3")),
			[
				"Production and Productivity",
				"Excavators and Volumes",
				"Availability and Breakdowns",
				"Diesel",
			],
		)

	def test_production_blocks_three_to_a_row(self):
		# col 4 everywhere; a full-width spacer after every third card, none at the end of a section
		blocks = content(load("production"))
		for b in blocks:
			if b["type"] in ("card", "shortcut"):
				self.assertEqual(b["data"]["col"], 4)
		run = 0
		for b in blocks:
			if b["type"] == "card":
				run += 1
				self.assertLessEqual(run, 3)
			elif b["type"] == "spacer":
				run = 0

	def test_production_cards_stay_compact(self):
		for label, (count, links) in cards(load("production")).items():
			with self.subTest(card=label):
				extra_settings_link = label == "Production Settings" and "Excavator Report Settings" in links
				self.assertLessEqual(count, 6 + int(extra_settings_link))

	def test_production_targets_linked_once_except_excavator_dashboard(self):
		doc = load("production")
		targets = [(e["link_type"], e["link_to"]) for e in doc["links"] if e["type"] == "Link"]
		targets += [(s["type"], s["link_to"]) for s in doc["shortcuts"]]
		excavator = ("Page", "excavator-production")
		self.assertEqual(targets.count(excavator), 2)
		targets.remove(excavator)
		self.assertEqual(len(targets), len(set(targets)))

	def test_production_tiles_come_before_the_cards_of_their_topic(self):
		for name, blocks in sections(load("production"), "h3").items():
			kinds = [b["type"] for b in blocks if b["type"] in ("shortcut", "card")]
			with self.subTest(topic=name):
				self.assertEqual(kinds, sorted(kinds, key=lambda k: k == "card"))

	def test_capture_cards_hold_only_doctypes(self):
		doc = load("production")
		capture_cards = {b["data"]["card_name"] for b in sections(doc)["Capture"] if b["type"] == "card"}
		current = None
		for e in doc["links"]:
			if e["type"] == "Card Break":
				current = e["label"]
			elif current in capture_cards:
				with self.subTest(link=e["label"]):
					self.assertEqual(e["link_type"], "DocType")

	def test_production_efficiency_tile_last_in_its_topic(self):
		blocks = sections(load("production"), "h3")["Production and Productivity"]
		tiles = [b["data"]["shortcut_name"] for b in blocks if b["type"] == "shortcut"]
		self.assertEqual(tiles[-1], "Production Efficiency")

	def test_only_intentional_report_links_also_have_dashboard_tiles(self):
		doc = load("production")
		shown = set()
		for s in doc["shortcuts"]:
			if s["type"] == "Page":
				page = s["link_to"]
				js = MODULE_DIR / "page" / page.replace("-", "_")
				for f in js.glob("*.js"):
					shown.update(
						(page, report)
						for report in re.findall(r'(?:REPORT_NAME = |report_name: )"([^"]+)"', f.read_text())
					)
		reports = {e["link_to"] for e in doc["links"] if e["type"] == "Link" and e["link_type"] == "Report"}
		# Keep these direct report links as well as their existing dashboard tiles.
		intentional = {
			("hourly-dashboard", "Hourly Dashboard"),
			("ceo-dashboard-1", "CEO Dashboard 1"),
			("site-volume-graphs", "CEO Dashboard One Graphs"),
			("diesel-cap", "Diesel Cap Report"),
		}
		self.assertEqual({(page, report) for page, report in shown if report in reports}, intentional)

	def test_only_requested_page_links_appear_in_production_cards(self):
		current = None
		actual = []
		for entry in load("production")["links"]:
			if entry["type"] == "Card Break":
				current = entry["label"]
			elif entry["type"] == "Link" and entry["link_type"] == "Page":
				actual.append((current, entry["link_to"]))
		self.assertCountEqual(actual, [
			("Breakdowns and Lost Hours", "employee-absenteeism-console"),
			("Excavator Reports", "excavator-production"),
		])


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

	def test_workspaces_come_first_then_most_used(self):
		types = [(i["type"], i["label"]) for i in self.items]
		first = [i for i in self.items if i["link_type"] == "Workspace"]
		self.assertEqual(self.items[: len(first)], first)
		self.assertEqual(types[len(first)], ("Section Break", "Most Used"))

	def test_most_used_children_are_forms_and_reports(self):
		start = next(n for n, i in enumerate(self.items) if i["label"] == "Most Used")
		children = []
		for i in self.items[start + 1 :]:
			if not i["child"]:
				break
			children.append(i)
		self.assertTrue(children)
		for i in children:
			with self.subTest(item=i["label"]):
				self.assertIn(i["link_type"], ("DocType", "Report"))

	def test_dashboard_pages_are_tiles_not_sidebar_items(self):
		tiles = {s["link_to"] for s in load("production")["shortcuts"] if s["type"] == "Page"}
		for i in self.items:
			if i["link_type"] == "Page":
				self.assertNotIn(i["link_to"], tiles)


if __name__ == "__main__":
	unittest.main()
