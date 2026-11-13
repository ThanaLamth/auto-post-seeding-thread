import io
import textwrap
from pathlib import Path

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

GOLD = (201, 164, 42)
BLACK = (8, 8, 8)
WHITE = (240, 240, 240)
SIZE = (1080, 1350)
FONT_BOLD = r"C:\Windows\Fonts\arialbd.ttf"
FONT_REGULAR = r"C:\Windows\Fonts\arial.ttf"


def download(url: str, session=requests) -> Image.Image:
    response = session.get(url, timeout=60)
    response.raise_for_status()
    return Image.open(io.BytesIO(response.content)).convert("RGB")


def _fit_font(draw, text, width, max_size, min_size, max_lines):
    for size in range(max_size, min_size - 1, -4):
        font = ImageFont.truetype(FONT_BOLD, size)
        chars = max(8, int(width / (size * 0.52)))
        lines = textwrap.wrap(text, chars)
        if len(lines) <= max_lines and all(draw.textlength(l, font=font) <= width for l in lines):
            return font, lines
    font = ImageFont.truetype(FONT_BOLD, min_size)
    return font, textwrap.wrap(text, max(8, int(width / (min_size * 0.52))))[:max_lines]


def make_card(image: Image.Image, headline: str, footer: str = "studio.kimq.tech") -> Image.Image:
    card = ImageOps.fit(image, SIZE, Image.LANCZOS).filter(ImageFilter.GaussianBlur(40))
    card = Image.blend(card, Image.new("RGB", SIZE, BLACK), 0.65)
    draw = ImageDraw.Draw(card)
    font, lines = _fit_font(draw, headline, SIZE[0] - 140, 64, 40, 3)
    y = 70
    for line in lines:
        draw.text((70, y), line, font=font, fill=GOLD)
        y += int(font.size * 1.22)
    top = y + 30
    bottom = SIZE[1] - 120
    box = (SIZE[0] - 140, bottom - top)
    shown = ImageOps.contain(image, box, Image.LANCZOS)
    x = (SIZE[0] - shown.width) // 2
    y2 = top + (box[1] - shown.height) // 2
    draw.rectangle((x - 6, y2 - 6, x + shown.width + 5, y2 + shown.height + 5), fill=GOLD)
    card.paste(shown, (x, y2))
    small = ImageFont.truetype(FONT_REGULAR, 34)
    brand = ImageFont.truetype(FONT_BOLD, 34)
    draw.text((70, SIZE[1] - 82), "KimQ Studio", font=brand, fill=GOLD)
    draw.text((SIZE[0] - 70 - draw.textlength(footer, font=small), SIZE[1] - 82), footer, font=small, fill=WHITE)
    return card


def produce(template: dict, headline: str, out_path: Path, session=requests) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    make_card(download(template["image_url"], session), headline).save(out_path, "JPEG", quality=92)
    return out_path