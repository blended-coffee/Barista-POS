"""Draws tickets on full pages for office printers, and prints them through their driver."""

import re
import subprocess
import sys

from PySide6.QtCore import QBuffer, QIODevice, QMarginsF, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen

from .tickets import BIG, NORMAL, TALL, Page

POINTS = {NORMAL: 10, TALL: 14, BIG: 18}
COLUMN = 105  # mm: a receipt stretched over a whole page is hard to read
MARGINS = QMarginsF(15, 15, 15, 15)


def draw(page: Page, device) -> None:
    """Draw on a QPdfWriter or QPrinter, using as many pages as needed."""
    painter = QPainter()
    if not painter.begin(device):
        raise OSError("the page couldn't be prepared")
    try:
        mm = device.logicalDpiX() / 25.4
        paper = painter.viewport()
        width = min(COLUMN * mm, paper.width())
        left, y = (paper.width() - width) / 2, 0.0
        for row in page:
            font = QFont("Inter")
            font.setPointSizeF(POINTS[row.size])
            font.setBold(row.bold)
            metrics = QFontMetricsF(font, device)
            gap = 1.2 * mm
            amount = metrics.horizontalAdvance(row.right) + 4 * mm if row.right else 0
            indent = 5 * mm if row.left.startswith(" ") else 0
            room = QRectF(0, 0, width - amount - indent, 1e6)
            flags = Qt.TextWordWrap | (Qt.AlignHCenter if row.center else Qt.AlignLeft)
            text = row.left.strip()
            height = gap if row.rule else max(metrics.boundingRect(room, flags, text).height(), metrics.height())
            if y and y + height > paper.height():
                device.newPage()
                y = 0.0
            if row.rule:
                painter.setPen(QPen(Qt.gray, 0.2 * mm))
                painter.drawLine(int(left), int(y + gap), int(left + width), int(y + gap))
                y += 2 * gap + height
                continue
            painter.setPen(Qt.black)
            painter.setFont(font)
            painter.drawText(QRectF(left + indent, y, room.width(), height), flags, text)
            if row.right:
                painter.drawText(QRectF(left, y, width, height), Qt.AlignRight | Qt.AlignBottom, row.right)
            y += height + gap
    finally:
        painter.end()


def pdf(page: Page, size: QPageSize.PageSizeId = QPageSize.A4) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    writer = QPdfWriter(buffer)
    writer.setResolution(300)
    writer.setTitle("Barista POS")
    writer.setPageLayout(QPageLayout(QPageSize(size), QPageLayout.Portrait, MARGINS, QPageLayout.Millimeter))
    draw(page, writer)
    return bytes(buffer.data())


def _paper(target: str) -> QPageSize.PageSizeId:
    """Letter if that is what the printer is set to, otherwise A4."""
    done = subprocess.run(["lpoptions", "-p", target, "-l"], capture_output=True, text=True, timeout=10)
    return QPageSize.Letter if re.search(r"^PageSize\b.*\*(Letter|na_letter)", done.stdout, re.M) else QPageSize.A4


def print_page(target: str, page: Page) -> None:
    """Raises OSError or a subprocess error if the print system refuses it."""
    if sys.platform == "win32":
        _windows(target, page)
        return
    subprocess.run(["lp", "-d", target, "-t", "Barista POS"], input=pdf(page, _paper(target)), check=True, capture_output=True, timeout=15)


def _windows(target: str, page: Page) -> None:
    from PySide6.QtPrintSupport import QPrinter

    printer = QPrinter(QPrinter.HighResolution)
    printer.setPrinterName(target)
    if not printer.isValid():
        raise OSError("Windows doesn't know this printer")
    printer.setDocName("Barista POS")
    printer.setPageMargins(MARGINS, QPageLayout.Millimeter)
    draw(page, printer)
