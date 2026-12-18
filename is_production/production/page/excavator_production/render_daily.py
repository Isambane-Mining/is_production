"""Shared artwork for the daily preview, PNG and PDF."""
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

NAVY, TEAL, GREY = "#112D40", "#00776E", "#506778"
PALE, MINT, WHITE = "#F0F5F8", "#E1F3EF", "#FFFFFF"


@lru_cache(maxsize=96)
def font(size, bold):
    for name in (("DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf") if bold
                 else ("DejaVuSans.ttf", "LiberationSans-Regular.ttf")):
        try:
            return ImageFont.truetype(name, size * 2)
        except OSError:
            continue
    return ImageFont.load_default(size=size * 2)


def volume(group):
    return f"{group.bcm:,.2f}".rstrip("0").rstrip(".")


def haul(group):
    return "—" if group.average is None else f"{group.average:.2f} km"


def planned(group):
    return "—" if group.planned is None else str(group.planned)


def render(site, period, hours, total, machines):
    rows = []
    for name, group in sorted(machines, key=lambda pair: (-pair[1].bcm, pair[0])):
        bands = sorted(group.bands, key=lambda label: tuple(map(float, label.split("–"))))
        lines = ["  /  ".join(bands[i:i+2]) for i in range(0, len(bands), 2)] or ["—"]
        rows.append((name, group, lines, max(57, len(lines)*20 + 16)))

    height = 356 + max(57, sum(r[-1] for r in rows))
    page = Image.new("RGB", (2328, height * 2), WHITE)
    draw = ImageDraw.Draw(page)

    def box(x, y, w, h, color):
        draw.rectangle((2*x, 2*y, 2*(x+w)-1, 2*(y+h)-1), fill=color)

    def text(x, y, label, size=17, color=NAVY, width=150, anchor="ms", bold=True):
        value = str(label)
        while size > 9 and font(size, bold).getlength(value) > width*2:
            size -= 1
        face = font(size, bold)
        if face.getlength(value) > width*2:
            value = value[:60]
            while face.getlength(value + "…") > width*2:
                value = value[:-1]
            value += "…"
        draw.text((2*x, 2*y), value, fill=color, font=face, anchor=anchor)

    box(0, 0, 1164, 148, NAVY)
    box(32, 21, 5, 16, "#FFBC46")
    text(46, 35, site.upper() + "    /    DAILY PRODUCTION", 15, "#AFDEDA", 820, "ls")
    text(1132, 35, "ISAMBANE MINING", 15, WHITE, 220, "rs")
    text(30, 88, "Excavator production", 42, WHITE, 690, "ls")
    if hours < 24:
        text(1132, 88, f"Partial day · {hours}/24 hours", 17, "#FFCE80", 320, "rs")
    text(32, 124, period, 18, WHITE, 1080, "ls", False)

    def averages(group):
        if not hours:
            return "—", "—"
        return f"{group.average_trucks(hours):.1f}", f"{group.average_loaded(hours):.1f}"

    assigned, loaded = averages(total)
    metrics = [(32, "Total BCM", volume(total)), (238, "Planned ADTs", planned(total)),
               (455, "Allocated ADT’s", assigned), (720, "ADTs with loads", loaded),
               (947, "Est. avg. haul", haul(total))]
    for i, (x, label, value) in enumerate(metrics):
        if i:
            box(x-17, 175, 1, 55, "#D5E1E4")
        text(x, 186, label, 14, GREY, 175, "ls")
        text(x, 226, value, 29, TEAL if i in (2, 3) else NAVY, 175, "ls")

    box(24, 253, 1116, 78, NAVY)
    box(365, 253, 456, 78, "#075952")
    for start, end, label in [(24, 365, "PRODUCTION"), (365, 821, "ADT PLAN  /  HOURLY AVERAGES"),
                              (821, 1140, "HAUL DISTANCE")]:
        text((start+end)/2, 277, label, 13, "#AFDEDA", end-start-24)
        box(start+12, 288, end-start-24, 1, "#5A8188")
    text(38, 316, "Excavator", 15, WHITE, 125, "ls")
    for x, label in [(208, "BCM"), (318, "Loads"), (431, "Planned ADTs"), (591, "Allocated ADT’s"),
                     (750, "ADTs with loads"), (913, "Bands (km)"), (1073, "Est. avg.")]:
        text(x, 316, label, 14, WHITE)

    peak = max([1] + [g.bcm for _, g in machines])
    y = 331
    if not rows:
        text(582, y+35, "No excavator assignments recorded.", 16, GREY, 850)
        y += 57
    for i, (name, group, lines, h) in enumerate(rows):
        if i % 2 == 0:
            box(24, y, 1116, h, PALE)
        box(365, y, 456, h, MINT if i % 2 == 0 else "#F2FAF8")
        mid = y + h//2
        text(38, mid+7, name, 18, NAVY, 108, "ls")
        text(208, mid+3, volume(group), 17, NAVY, 110)
        box(171, mid+11, 74, 4, "#D3E2E3")
        if group.bcm > 0:
            box(171, mid+11, max(1, round(74*group.bcm/peak)), 4, TEAL)
        assigned, loaded = averages(group)
        text(318, mid+7, f"{group.loads:,}", 18, NAVY, 80)
        text(431, mid+7, planned(group), 18, NAVY, 115)
        text(591, mid+7, assigned, 18, TEAL)
        text(750, mid+7, loaded, 18, TEAL, 125)
        for j, line in enumerate(lines):
            text(913, mid+6+20*j-10*(len(lines)-1), line, 15, NAVY, 178, bold=False)
        text(1073, mid+7, haul(group), 18, NAVY, 124)
        y += h
    box(24, y, 1116, 1, "#CEDDE1")
    return [page]
