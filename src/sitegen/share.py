"""Share images (1200x630 PNG) for social cards: one per city, one for the homepage.

Original design in the site's own palette: night background, two receipt slips for the cheapest
and priciest basket. No Taco Bell logo or artwork. Fonts are bundled (SIL Open Font License) in
assets/fonts so the images look the same on every machine.
"""

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from sitegen.data import CityData
from sitegen.layout import long_date, money

W, H = 1200, 630
NIGHT, RULE, TEXT, DIM = (11, 10, 13), (44, 40, 50), (236, 232, 225), (154, 148, 163)
MAGENTA, PURPLE = (255, 45, 149), (162, 116, 255)
PAPER, INK, INK_DIM = (242, 237, 227), (29, 26, 23), (107, 100, 90)
INK_CHEAP, INK_PRICEY = (179, 0, 91), (90, 43, 196)

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / name), size)


def _display(size):
    return _font("BarlowCondensed-ExtraBold.ttf", size)


def _mono(size, bold=False):
    return _font("IBMPlexMono-Bold.ttf" if bold else "IBMPlexMono-Regular.ttf", size)


def _fit(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> str:
    """Shorten text with an ellipsis until it fits in width pixels."""
    if draw.textlength(text, font=font) <= width:
        return text
    while text and draw.textlength(text + "…", font=font) > width:
        text = text[:-1]
    return text.rstrip(" ,") + "…"


def _frame(draw: ImageDraw.ImageDraw, kicker: str, footer: str) -> None:
    draw.rectangle([0, 0, W, H], fill=NIGHT)
    draw.rectangle([0, 0, 10, H], fill=MAGENTA)
    draw.text((64, 48), kicker.upper(), font=_mono(22, bold=True), fill=DIM)
    draw.line([64, H - 78, W - 64, H - 78], fill=RULE, width=2)
    draw.text((64, H - 62), footer, font=_mono(20), fill=DIM)


def _slip(img: Image.Image, x: int, y: int, w: int, h: int, label: str, price: str,
          lines: list[str], ink) -> None:
    draw = ImageDraw.Draw(img)
    tooth = 12
    draw.rectangle([x, y, x + w, y + h - tooth], fill=PAPER)
    for tx in range(x, x + w - tooth * 2 + 1, tooth * 2):   # torn bottom edge, inside the slip
        draw.polygon([(tx, y + h - tooth), (tx + tooth * 2, y + h - tooth), (tx + tooth, y + h)],
                     fill=PAPER)
    draw.text((x + 28, y + 24), label.upper(), font=_mono(22, bold=True), fill=ink)
    draw.text((x + 24, y + 50), price, font=_display(112), fill=ink)
    yy = y + 180
    for line in lines:
        draw.text((x + 28, yy), _fit(draw, line.upper(), _mono(21), w - 56), font=_mono(21),
                  fill=INK if line is lines[0] else INK_DIM)
        yy += 32


def _save(img: Image.Image, path: Path) -> None:
    """Palette PNG: flat colours compress to a few tens of KB."""
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    img.quantize(colors=64, method=Image.Quantize.MEDIANCUT).save(buf, "PNG", optimize=True)
    path.write_bytes(buf.getvalue())


def _where(s: dict, area_label: str) -> str:
    """'Jackson Heights · Queens', or just 'Staten Island' when the two are the same."""
    loc = s.get("city") or ""
    return area_label if not loc or loc == s["borough"] else f"{loc} · {area_label}"


def city_image(c: CityData, path: Path, host: str) -> None:
    img = Image.new("RGB", (W, H), NIGHT)
    draw = ImageDraw.Draw(img)
    _frame(draw, f"Same {len(c.basket)}-item order · {len(c.ranked)} stores ranked",
           f"Prices checked {long_date(c.run_date)} · {host} · Unofficial")
    draw.text((60, 78), _fit(draw, c.name.upper(), _display(104), W - 120), font=_display(104),
              fill=TEXT)
    lo, hi = c.ranked[0], c.ranked[-1]
    area = {a.name: a.label for a in c.areas}
    for i, (s, label, ink) in enumerate([(lo, "Cheapest", INK_CHEAP), (hi, "Priciest", INK_PRICEY)]):
        _slip(img, 64 + i * 552, 214, 520, 316, label, money(s["basket_total"]),
              [s["street"], _where(s, area[s["borough"]])], ink)
    _save(img, path)


def home_image(cities: list[CityData], path: Path, host: str) -> None:
    img = Image.new("RGB", (W, H), NIGHT)
    draw = ImageDraw.Draw(img)
    latest = max(c.run_date for c in cities)
    _frame(draw, f"Weekly Taco Bell menu prices · {sum(len(c.stores) for c in cities)} stores",
           f"Prices checked {long_date(latest)} · {host} · Unofficial")
    draw.text((60, 78), "SAME ORDER. DIFFERENT PRICE.", font=_display(84), fill=TEXT)
    draw.text((64, 182), "CHEAPEST → PRICIEST BASKET, BY CITY", font=_mono(20, bold=True), fill=DIM)
    y = 222
    row_h = min(44, (H - 100 - y) // max(1, len(cities)))
    for c in cities:
        if not c.ranked:
            continue
        lo, hi = c.ranked[0]["basket_total"], c.ranked[-1]["basket_total"]
        draw.text((64, y), c.name.upper(), font=_mono(26, bold=True), fill=TEXT)
        draw.text((620, y), money(lo), font=_mono(26, bold=True), fill=MAGENTA)
        draw.text((790, y), "→", font=_mono(26), fill=DIM)
        draw.text((850, y), money(hi), font=_mono(26, bold=True), fill=PURPLE)
        y += row_h
    _save(img, path)


def write_images(cities: list[CityData], out: Path, host: str) -> list[Path]:
    written = []
    for c in cities:
        if len(c.ranked) < 3:
            continue
        p = out / "share" / f"{c.id}.png"
        city_image(c, p, host)
        written.append(p)
    home_image(cities, out / "share" / "home.png", host)
    written.append(out / "share" / "home.png")
    return written
