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
    def trucks(group):
        return f"{group.average_trucks(hours):.1f}" if hours else "—"

    def haul(group):
        return f"{group.average:.2f} km" if group.average is not None else "—"

    def volume(group):
        return f"{group.bcm:,.2f}".rstrip("0").rstrip(".")

    rows = []
    for name, group in sorted(machines, key=lambda pair: (-pair[1].bcm, pair[0])):
        bands = sorted(group.bands, key=lambda label: float(label.split("–")[0]))
        lines = ["   /   ".join(bands[i:i+2]) for i in range(0, len(bands), 2)] or ["—"]
        rows.append((name, group, lines, max(60, 22*len(lines)+16)))
    page = Sheet(312 + max(60, sum(r[-1] for r in rows)))
    page.box(0, 0, 830, 144, NAVY)
    page.box(32, 24, 5, 17, "#FFBB48")
    page.text(48, 39, site.upper() + "    /    DAILY PRODUCTION", 15, True, "#ACDCD9", 488)
    page.text(798, 39, "ISAMBANE MINING", 15, True, WHITE, right=True)
    page.text(32, 86, "Excavator production", 36, True, WHITE)
    if hours < 24:
        page.text(798, 86, f"Partial day · {hours}/24 h", 16, True, "#FFCE80", right=True)
    page.text(32, 121, period, 17, False, WHITE, 760)
    for x, label, value in [(32, "Total BCM", volume(total)), (290, "Avg. trucks per hour", trucks(total)),
                            (585, "Est. average haul", haul(total))]:
        page.text(x, 177, label, 16, True, GREY)
        page.text(x, 217, value, 32, True, TEAL if x == 290 else NAVY, 215)
    page.box(24, 242, 782, 45, NAVY, 7)
    for x, label in [(38, "Excavator"), (178, "BCM"), (325, "Avg. trucks / hr"),
                     (493, "Haul bands (km)"), (701, "Avg. haul")]:
        page.text(x, 270, label, 15, True, WHITE)
    peak = max([1] + [group.bcm for _, group in machines])
    y = 288
    if not rows:
        page.text(38, y+37, "No excavator assignments recorded.", 16, False, GREY)
    for i, (name, group, lines, height) in enumerate(rows):
        if i % 2 == 0:
            page.box(24, y, 782, height, PALE)
        mid = y + height//2
        page.text(38, mid+7, name, 18, True, width=130)
        page.text(178, mid+7, volume(group), 17, True, width=60)
        page.box(242, mid-3, 61, 7, "#D8E5E8", 3)
        if group.bcm > 0:
            page.box(242, mid-3, max(1, int(61*group.bcm/peak)), 7, TEAL, 3)
        page.text(401, mid+7, trucks(group), 20, True, TEAL, right=True)
        for j, line in enumerate(lines):
            page.text(493, mid+6+22*j-11*(len(lines)-1), line, 15, width=186)
        page.text(785, mid+7, haul(group), 17, True, right=True)
        y += height
    return [page.image]
