"""The on-screen report and both downloads share the same artwork."""
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

NAVY, TEAL, GREY = "#122D40", "#00796F", "#486175"
PALE, WHITE = "#F1F6F8", "#FFFFFF"


@lru_cache(maxsize=80)
def font(size, bold):
    for family in ("DejaVuSans", "LiberationSans"):
        try:
            suffix = "-Bold" if bold else ("-Regular" if family == "LiberationSans" else "")
            return ImageFont.truetype(f"{family}{suffix}.ttf", size * 2)
        except OSError:
            continue
    return ImageFont.load_default(size=size * 2)


class Sheet:
    def __init__(self, height):
        self.image = Image.new("RGB", (1660, height * 2), WHITE)
        self.draw = ImageDraw.Draw(self.image)

    def box(self, x, y, w, h, color, radius=0):
        self.draw.rounded_rectangle((2*x, 2*y, 2*(x+w), 2*(y+h)), radius*2, fill=color)

    def text(self, x, y, value, size=16, bold=False, color=NAVY, width=None, right=False):
        value = str(value)
        while width and size > 9 and self.draw.textlength(value, font(size, bold)) > width*2:
            size -= 1
        self.draw.text((2*x, 2*y), value, color, font(size, bold), anchor="rs" if right else "ls")


def render(site, period, hours, total, machines):
    rows = []
    for name, group in machines:
        lines = []
        for band, fleet in group.lines():
            for start in range(0, len(fleet), 6):
                lines.append((band if start == 0 else "", fleet[start:start+6]))
        rows.append((name, group, lines, 20 + 34 * len(lines)))
    height = 362 + max(80, sum(row[-1] for row in rows))
    page = Sheet(height)
    page.box(0, 0, 830, 144, NAVY)
    page.box(32, 24, 5, 17, "#FFBB48")
    page.text(48, 39, site.upper(), 16, True, "#ACDCD9", 475)
    page.text(798, 39, "ISAMBANE MINING", 15, True, WHITE, right=True)
    page.text(32, 86, "Excavator production", 36, True, WHITE)
    page.text(32, 121, period, 17, False, WHITE)

    def volume(group):
        return f"{group.bcm:,.2f}".rstrip("0").rstrip(".")

    def average(group):
        return f"{group.average:.2f} km" if group.average is not None else "—"

    for x, title, value in [(32, "Total BCM", volume(total)), (312, "Distinct trucks", len(total.trucks)),
                            (570, "Est. average haul", average(total))]:
        page.text(x, 175, title, 15, True, GREY)
        page.text(x, 210, value, 27, True, TEAL if x == 570 else NAVY, 220)
    page.box(24, 231, 782, 42, NAVY, 7)
    for x, label in [(35, "Excavator"), (145, "BCM"), (218, "Trucks"),
                     (294, "Allocated trucks"), (630, "Distance"), (724, "Avg. haul")]:
        page.text(x, 257, label, 14, True, WHITE)
    y = 274
    if not rows:
        page.text(35, y+45, "No truck allocations recorded.", 17, False, GREY)
    for i, (name, group, lines, h) in enumerate(rows):
        if i % 2 == 0:
            page.box(24, y, 782, h, PALE)
        page.text(35, y+33, name, 17, True, width=100)
        page.text(196, y+33, volume(group), 16, True, width=61, right=True)
        page.text(253, y+33, len(group.trucks), 17, True, TEAL, right=True)
        page.text(796, y+33, average(group), 16, True, TEAL, 76, True)
        for j, (band, fleet) in enumerate(lines):
            top = y+13+34*j
            page.text(630, top+19, band, 14, False, GREY, 86)
            for k, truck in enumerate(fleet):
                x = 287 + 56*k
                page.box(x, top, 52, 28, "#DDF0ED", 5)
                width = min(48, page.draw.textlength(truck, font(13, True))/2)
                page.text(x+(52-width)/2, top+19, truck, 13, True, "#135851", 48)
        y += h
    page.box(24, height-80, 782, 1, "#CBD9E0")
    page.text(32, height-53, f"Distance available for {total.known:,} of {total.loads:,} loads", 15, True)
    page.text(798, height-53, f"{hours} of 24 hours recorded", 15, True,
              GREY if hours == 24 else "#985300", right=True)
    page.text(32, height-30, "Average haul uses range midpoints weighted by loads. Missing distances are excluded.", 14, False, GREY)
    page.text(32, height-10, "Trucks can appear in multiple bands but count once per excavator and once sitewide.", 14, False, GREY)
    return [page.image]
