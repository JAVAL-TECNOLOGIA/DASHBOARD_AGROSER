from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont, ImageOps


FONT_CANDIDATES = (
    r'C:\Windows\Fonts\arialbd.ttf',
    r'C:\Windows\Fonts\arial.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
)


def _load_font(size: int):
    for font_path in FONT_CANDIDATES:
        if Path(font_path).is_file():
            try:
                return ImageFont.truetype(font_path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _resample_filter():
    if hasattr(Image, 'Resampling'):
        return Image.Resampling.LANCZOS
    return Image.LANCZOS


def _measure_text_bbox(draw, text: str, font):
    if hasattr(draw, 'textbbox'):
        left, top, right, bottom = draw.textbbox((0, 0), text, font=font)
        return left, top, right - left, bottom - top
    width, height = draw.textsize(text, font=font)
    return 0, 0, width, height


def _find_logo_path():
    base = Path(getattr(settings, 'BASE_DIR', Path(__file__).resolve().parents[2]))
    for filename in ('agroservice-corporativo.png', 'agroservice.png'):
        candidate = base / 'static' / 'assets' / 'img' / 'logo' / filename
        if candidate.is_file():
            return candidate
    return None


def _draw_top_left_logo(overlay: Image.Image, width: int, height: int, margin: int):
    logo_path = _find_logo_path()
    if not logo_path:
        return
    try:
        with Image.open(logo_path) as opened:
            logo = opened.convert('RGBA')
    except OSError:
        return

    target_w = max(90, min(260, int(width * 0.22)))
    max_h = max(40, int(height * 0.14))
    src_w, src_h = logo.size
    if src_w <= 0 or src_h <= 0:
        return
    scale = min(target_w / float(src_w), max_h / float(src_h))
    new_w = max(1, int(src_w * scale))
    new_h = max(1, int(src_h * scale))
    logo = logo.resize((new_w, new_h), _resample_filter())

    # Apply ~0.78 opacity to logo alpha channel
    alpha = logo.getchannel('A').point(lambda px: int(px * 0.78))
    logo.putalpha(alpha)

    pad = max(8, int(new_w * 0.08))
    card_x1 = margin
    card_y1 = margin
    card_x2 = card_x1 + new_w + pad * 2
    card_y2 = card_y1 + new_h + pad * 2

    draw = ImageDraw.Draw(overlay)
    draw.rectangle([card_x1, card_y1, card_x2, card_y2], fill=(255, 255, 255, 165))
    overlay.alpha_composite(logo, dest=(card_x1 + pad, card_y1 + pad))


def apply_timestamp_watermark(
    raw_bytes: bytes,
    timestamp_dt,
    label: str = '',
    max_dimension: int = 2000,
    jpeg_quality: int = 86,
):
    """Corrige orientación EXIF y aplica logo Agroservice arriba-izquierda + franja inferior con fecha/hora."""
    with Image.open(BytesIO(raw_bytes)) as opened:
        image = ImageOps.exif_transpose(opened).convert('RGBA')

    width, height = image.size
    if max(width, height) > max_dimension:
        ratio = max_dimension / float(max(width, height))
        new_size = (max(1, int(width * ratio)), max(1, int(height * ratio)))
        image = image.resize(new_size, _resample_filter())
        width, height = image.size

    local_dt = timezone.localtime(timestamp_dt) if timezone.is_aware(timestamp_dt) else timestamp_dt
    ts_str = local_dt.strftime('%d/%m/%Y %H:%M:%S')
    clean_label = str(label or '').strip()
    footer_text = f'AGROSERVICE  •  {ts_str}'
    if clean_label:
        footer_text = f'{footer_text}  •  {clean_label}'

    overlay = Image.new('RGBA', image.size, (0, 0, 0, 0))
    margin = max(14, int(width * 0.02))

    # 1. Logo semitransparente de Agroservice arriba a la izquierda
    _draw_top_left_logo(overlay, width, height, margin)

    # 2. Franja oscura translúcida de borde a borde en la parte inferior
    draw = ImageDraw.Draw(overlay)
    max_text_w = max(80, width - margin * 2)
    font_size = max(16, int(width * 0.024))
    font = _load_font(font_size)
    left_off, top_off, text_w, text_h = _measure_text_bbox(draw, footer_text, font)
    while font_size > 11 and text_w > max_text_w:
        font_size -= 1
        font = _load_font(font_size)
        left_off, top_off, text_w, text_h = _measure_text_bbox(draw, footer_text, font)

    bar_pad_y = max(10, int(font_size * 0.65))
    bar_h = max(34, text_h + bar_pad_y * 2)
    bar_y1 = max(0, height - bar_h)

    draw.rectangle([0, bar_y1, width, height], fill=(18, 22, 28, 195))
    text_x = margin - left_off
    text_y = bar_y1 + (bar_h - text_h) / 2.0 - top_off
    draw.text((text_x, text_y), footer_text, font=font, fill=(255, 255, 255, 255))

    composed = Image.alpha_composite(image, overlay).convert('RGB')
    output = BytesIO()
    composed.save(output, format='JPEG', quality=jpeg_quality, optimize=True)
    return output.getvalue(), 'image/jpeg', '.jpg'
