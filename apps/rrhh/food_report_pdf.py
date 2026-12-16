from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape

from django.conf import settings
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


NAVY = colors.HexColor('#102f4d')
GREEN = colors.HexColor('#0b7551')
PALE = colors.HexColor('#f4f7f9')
GRID = colors.HexColor('#cbd5df')


def _text(value, default='-'):
    value = str(value or '').strip()
    return value or default


def _safe(value, default='-'):
    return escape(_text(value, default))


def _file_payload(field):
    if not field or not getattr(field, 'name', ''):
        return None
    try:
        field.open('rb')
        payload = field.read()
        field.close()
        ImageReader(BytesIO(payload)).getSize()
        return payload
    except Exception:
        try:
            field.close()
        except Exception:
            pass
        return None


def _payload_image(payload, width, height, missing, style):
    if not payload:
        return Paragraph(missing, style)
    return Image(BytesIO(payload), width=width, height=height, kind='proportional')


def build_food_report_pdf(rows, date_from, date_to, concessionaire, profiles):
    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=9 * mm,
        bottomMargin=11 * mm,
        title='Reporte de almuerzos y cenas',
        author='Agroservice Ica Sur S.A.C.',
    )
    styles = getSampleStyleSheet()
    title = ParagraphStyle(
        'FoodTitle', parent=styles['Title'], textColor=NAVY,
        fontName='Helvetica-Bold', fontSize=16, leading=19,
    )
    center = ParagraphStyle(
        'FoodCenter', parent=styles['BodyText'], alignment=TA_CENTER,
        fontSize=6.5, leading=7.5, textColor=NAVY,
    )
    cell = ParagraphStyle(
        'FoodCell', parent=styles['BodyText'], fontSize=6.6,
        leading=7.8, textColor=NAVY,
    )
    cell_bold = ParagraphStyle(
        'FoodCellBold', parent=cell, fontName='Helvetica-Bold',
    )

    logo_path = Path(settings.BASE_DIR) / 'static' / 'assets' / 'img' / 'logo' / 'agroservice-corporativo.png'
    logo = Image(str(logo_path), width=35 * mm, height=16 * mm, kind='proportional') if logo_path.is_file() else ''
    period = date_from.strftime('%d/%m/%Y')
    if date_to != date_from:
        period = '{} al {}'.format(period, date_to.strftime('%d/%m/%Y'))
    vendor = concessionaire.business_name if concessionaire else 'Todos los concesionarios'
    heading = Table([
        [logo, Paragraph('REPORTE DE ALMUERZOS Y CENAS', title), Paragraph(
            '<b>Periodo:</b> {}<br/><b>Concesionario:</b> {}'.format(period, _safe(vendor)), cell
        )],
    ], colWidths=[43 * mm, 126 * mm, 103 * mm])
    heading.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('ALIGN', (2, 0), (2, 0), 'RIGHT'),
        ('LINEBELOW', (0, 0), (-1, -1), 1.4, GREEN),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))

    identity_assets = {
        document: {
            'photo': _file_payload(profile.photo),
            'signature': _file_payload(profile.signature),
        }
        for document, profile in profiles.items()
    }
    data = [[
        Paragraph('FECHA', center), Paragraph('DNI', center),
        Paragraph('TRABAJADOR', center), Paragraph('SERVICIO', center),
        Paragraph('CONCESIONARIO', center), Paragraph('OPERADOR', center),
        Paragraph('FOTO', center), Paragraph('FIRMA DIGITAL', center),
    ]]
    for row in rows:
        document_number = _text(row.voucher.worker_document, '')
        assets = identity_assets.get(document_number, {})
        photo = _payload_image(
            assets.get('photo'), 17 * mm, 19 * mm,
            'Sin registrar', center,
        )
        signature = _payload_image(
            assets.get('signature'), 30 * mm, 12 * mm,
            'Sin registrar', center,
        )
        operator_name = '{} {}'.format(
            row.scanned_by.first_name or '', row.scanned_by.last_name or ''
        ).strip() or row.scanned_by.username
        data.append([
            Paragraph(row.voucher.service_date.strftime('%d/%m/%Y'), center),
            Paragraph(document_number or '-', center),
            Paragraph(_safe(row.voucher.worker_name, 'Sin nombre'), cell_bold),
            Paragraph(_safe(row.voucher.get_meal_type_display()), center),
            Paragraph(_safe(
                row.concessionaire.business_name if row.concessionaire else None,
                'Sin asignar',
            ), cell),
            Paragraph(_safe(operator_name), cell),
            photo,
            signature,
        ])
    if len(data) == 1:
        data.append(['', '', Paragraph('No hay consumos para los filtros seleccionados.', center), '', '', '', '', ''])

    table = Table(
        data,
        repeatRows=1,
        colWidths=[19 * mm, 21 * mm, 48 * mm, 19 * mm, 51 * mm, 35 * mm, 28 * mm, 42 * mm],
        hAlign='CENTER',
    )
    table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.white),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('GRID', (0, 0), (-1, -1), 0.35, GRID),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('ALIGN', (0, 1), (1, -1), 'CENTER'),
        ('ALIGN', (3, 1), (3, -1), 'CENTER'),
        ('ALIGN', (6, 1), (7, -1), 'CENTER'),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, PALE]),
        ('LEFTPADDING', (0, 0), (-1, -1), 3),
        ('RIGHTPADDING', (0, 0), (-1, -1), 3),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('SPAN', (2, 1), (5, 1)) if len(data) == 2 and not rows else ('GRID', (0, 0), (-1, -1), 0.35, GRID),
    ]))

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(GREEN)
        canvas.setLineWidth(.5)
        canvas.line(10 * mm, 7 * mm, landscape(A4)[0] - 10 * mm, 7 * mm)
        canvas.setFont('Helvetica', 6.5)
        canvas.setFillColor(colors.HexColor('#708090'))
        canvas.drawString(10 * mm, 4 * mm, 'AGROSERVICE ICA SUR S.A.C. · Reporte de control de alimentación')
        canvas.drawRightString(landscape(A4)[0] - 10 * mm, 4 * mm, 'Página {}'.format(doc.page))
        canvas.restoreState()

    document.build([heading, Spacer(1, 5 * mm), table], onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()
