"""Lightweight click-through comic speech bubble for Typing Companion persona short lines."""
from __future__ import annotations

import sys
from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .layout import LINEART_HEX, UI_FONT_FAMILY

_BASE_FLAGS = (
    Qt.WindowType.FramelessWindowHint
    | Qt.WindowType.Tool
    | Qt.WindowType.WindowDoesNotAcceptFocus
    | Qt.WindowType.WindowTransparentForInput
    | Qt.WindowType.NoDropShadowWindowHint
)


class CompanionSpeechBubble(QWidget):
    """Independent transient comic pill floating near the typing companion without blocking input."""

    MAX_TEXT_W = 196
    PAD_X = 13
    PAD_Y = 7
    TAIL_H = 8
    SHADOW_PAD = 4

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, _BASE_FLAGS | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        if sys.platform == 'darwin':
            try:
                from mac_native import overlay
                overlay(self)
            except Exception:
                pass

        self.current_text: str = ''
        self._tail_dir: str = 'bottom'  # 'bottom' | 'top' | 'left' | 'right'
        self._on_top: bool = True

        self._font = QFont(UI_FONT_FAMILY)
        self._font.setPixelSize(12)
        self._font.setWeight(QFont.Weight.DemiBold)

        self._star_font = QFont(UI_FONT_FAMILY)
        self._star_font.setPixelSize(9)
        self._star_font.setWeight(QFont.Weight.Bold)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.dismiss)

    def _measure_size(self, text: str) -> QSize:
        fm = QFontMetricsF(self._font)
        flags = int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignCenter)
        br = fm.boundingRect(QRectF(0.0, 0.0, float(self.MAX_TEXT_W), 160.0), flags, text)
        box_w = max(78, int(round(br.width())) + self.PAD_X * 2 + 10)
        box_h = max(30, int(round(br.height())) + self.PAD_Y * 2)
        return QSize(box_w + self.SHADOW_PAD * 2, box_h + self.TAIL_H + self.SHADOW_PAD * 2)

    def _clamp_rect(self, x: int, y: int, w: int, h: int, screen_rect: QRect) -> QRect:
        if screen_rect.isNull() or screen_rect.width() <= 0 or screen_rect.height() <= 0:
            return QRect(x, y, w, h)
        min_x = screen_rect.left() + 4
        max_x = max(min_x, screen_rect.right() - w - 3)
        min_y = screen_rect.top() + 4
        max_y = max(min_y, screen_rect.bottom() - h - 3)
        return QRect(max(min_x, min(x, max_x)), max(min_y, min(y, max_y)), w, h)

    def _compute_placement(
        self,
        anchor_rect: QRect,
        avoid_rect: QRect | None,
        screen_rect: QRect,
        peek_edge: str,
    ) -> tuple[QRect, str]:
        w, h = self.width(), self.height()
        cx = anchor_rect.center().x()
        cy = anchor_rect.center().y()
        head_top = anchor_rect.top() + 8
        candidates: list[tuple[int, int, str]] = []

        head_guard: QRect | None = None
        if peek_edge == 'left':
            candidates.extend([
                (anchor_rect.left() + 92, cy - h - 22, 'bottom'),
                (anchor_rect.left() + 104, cy - h // 2, 'left'),
                (anchor_rect.left() + 92, cy + 28, 'top'),
            ])
        elif peek_edge == 'right':
            candidates.extend([
                (anchor_rect.right() - 92 - w, cy - h - 22, 'bottom'),
                (anchor_rect.right() - 104 - w, cy - h // 2, 'right'),
                (anchor_rect.right() - 92 - w, cy + 28, 'top'),
            ])
        elif peek_edge == 'top':
            head_guard = QRect(cx - 52, anchor_rect.top(), 104, 98)
            candidates.extend([
                (cx - w // 2, anchor_rect.top() + 102, 'top'),
                (head_guard.left() - w - 8, anchor_rect.top() + 42, 'top'),
                (head_guard.right() + 8, anchor_rect.top() + 42, 'top'),
                (cx - w // 2, anchor_rect.top() + 168, 'top'),
            ])
        elif peek_edge == 'bottom':
            candidates.extend([
                (cx - w // 2, anchor_rect.bottom() - 96 - h, 'bottom'),
                (cx - w - 24, anchor_rect.bottom() - 80 - h, 'bottom'),
                (cx + 24, anchor_rect.bottom() - 80 - h, 'bottom'),
            ])
        else:
            head_guard = QRect(
                anchor_rect.left() + max(56, anchor_rect.width() // 4),
                anchor_rect.top() + 8,
                max(60, anchor_rect.width() // 2),
                min(120, anchor_rect.height() // 2 + 12),
            )
            candidates.extend([
                (cx - w // 2, head_top - h + 4, 'bottom'),
                (head_guard.left() - w - 6, head_top + 12, 'bottom'),
                (head_guard.right() + 6, head_top + 12, 'bottom'),
                (cx - w // 2, head_top - h - 56, 'bottom'),
                (cx - w // 2, anchor_rect.bottom() + 4, 'top'),
            ])

        has_avoid = avoid_rect is not None and not avoid_rect.isNull() and avoid_rect.width() > 0 and avoid_rect.height() > 0
        fallback: tuple[QRect, str] | None = None
        for raw_x, raw_y, tail in candidates:
            rect = self._clamp_rect(raw_x, raw_y, w, h, screen_rect)
            if fallback is None:
                fallback = (rect, tail)
            if has_avoid and rect.intersects(avoid_rect):
                continue
            if head_guard is not None and rect.intersects(head_guard):
                continue
            return rect, tail
        # If every preset intersects avoid_rect or head_guard, push beside avoid_rect first (then above/below)
        if has_avoid and avoid_rect is not None:
            alt_list = (
                (
                    (avoid_rect.left() - w - 8, avoid_rect.center().y() - h // 2, 'top'),
                    (avoid_rect.right() + 8, avoid_rect.center().y() - h // 2, 'top'),
                    (cx - w // 2, avoid_rect.bottom() + 8, 'top'),
                    (cx - w // 2, avoid_rect.top() - h - 8, 'bottom'),
                )
                if peek_edge == 'top'
                else (
                    (avoid_rect.left() - w - 8, avoid_rect.center().y() - h // 2, 'bottom'),
                    (avoid_rect.right() + 8, avoid_rect.center().y() - h // 2, 'bottom'),
                    (cx - w // 2, avoid_rect.top() - h - 8, 'bottom'),
                    (cx - w // 2, avoid_rect.bottom() + 8, 'top'),
                )
            )
            for alt_x, alt_y, tail in alt_list:
                rect = self._clamp_rect(alt_x, alt_y, w, h, screen_rect)
                if not rect.intersects(avoid_rect) and (head_guard is None or not rect.intersects(head_guard)):
                    return rect, tail
            for alt_x, alt_y, tail in alt_list:
                rect = self._clamp_rect(alt_x, alt_y, w, h, screen_rect)
                if not rect.intersects(avoid_rect):
                    return rect, tail
        return fallback or (self._clamp_rect(cx - w // 2, head_top - h, w, h, screen_rect), 'bottom')

    def show_line(
        self,
        text: str,
        anchor_rect: QRect,
        avoid_rect: QRect | None,
        screen_rect: QRect,
        duration_ms: int = 3400,
        peek_edge: str = 'none',
        on_top: bool = True,
    ) -> None:
        cleaned = str(text or '').strip()[:80]
        if not cleaned:
            self.dismiss()
            return
        if bool(on_top) != self._on_top:
            self._on_top = bool(on_top)
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, self._on_top)
        self.current_text = cleaned
        sz = self._measure_size(cleaned)
        self.resize(sz)
        rect, tail = self._compute_placement(anchor_rect, avoid_rect, screen_rect, peek_edge)
        self._tail_dir = tail
        self.move(rect.topLeft())
        self.show()
        if self._on_top:
            self.raise_()
        self.update()
        self._hide_timer.start(max(1200, int(duration_ms)))

    def reposition(
        self,
        anchor_rect: QRect,
        avoid_rect: QRect | None,
        screen_rect: QRect,
        peek_edge: str = 'none',
    ) -> None:
        if not self.current_text:
            return
        rect, tail = self._compute_placement(anchor_rect, avoid_rect, screen_rect, peek_edge)
        self._tail_dir = tail
        self.move(rect.topLeft())
        self.update()

    def dismiss(self) -> None:
        self._hide_timer.stop()
        if self.isVisible():
            self.hide()

    def paintEvent(self, event) -> None:
        if not self.current_text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        pad = float(self.SHADOW_PAD)
        tail_h = float(self.TAIL_H)
        bw = float(self.width()) - pad * 2.0
        bh = float(self.height()) - pad * 2.0 - tail_h
        bx = pad
        by = pad + (tail_h if self._tail_dir == 'top' else 0.0)
        box = QRectF(bx, by, bw, bh)

        # Soft lilac drop shadow
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(58, 45, 74, 34))
        p.drawRoundedRect(box.translated(1.2, 2.4), 12.0, 12.0)

        # Comic speech capsule
        p.setBrush(QColor('#fcfaff'))
        p.setPen(QPen(QColor(LINEART_HEX), 1.8))
        p.drawRoundedRect(box, 12.0, 12.0)

        # Directional pointer tail
        tx = bx + bw * 0.34
        tail = QPainterPath()
        if self._tail_dir == 'top':
            tail.moveTo(tx - 5.5, by + 1.0)
            tail.lineTo(tx - 2.0, by - tail_h + 1.0)
            tail.lineTo(tx + 6.0, by + 1.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.fillPath(tail, QColor('#fcfaff'))
            p.setPen(QPen(QColor(LINEART_HEX), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(QPointF(tx - 5.5, by), QPointF(tx - 2.0, by - tail_h + 1.0))
            p.drawLine(QPointF(tx - 2.0, by - tail_h + 1.0), QPointF(tx + 6.0, by))
        else:
            bot = by + bh
            tail.moveTo(tx - 5.5, bot - 1.0)
            tail.lineTo(tx - 2.0, bot + tail_h - 1.0)
            tail.lineTo(tx + 6.0, bot - 1.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.fillPath(tail, QColor('#fcfaff'))
            p.setPen(QPen(QColor(LINEART_HEX), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(QPointF(tx - 5.5, bot), QPointF(tx - 2.0, bot + tail_h - 1.0))
            p.drawLine(QPointF(tx - 2.0, bot + tail_h - 1.0), QPointF(tx + 6.0, bot))

        # Subtle 4-point lavender star accent
        p.setFont(self._star_font)
        p.setPen(QColor('#9b7cf0'))
        p.drawText(QPointF(bx + 6.0, by + 11.5), '✦')

        # Crisp centered wrapped text
        p.setFont(self._font)
        p.setPen(QColor(LINEART_HEX))
        text_rect = box.adjusted(self.PAD_X + 3, self.PAD_Y - 1, -self.PAD_X + 2, -self.PAD_Y + 1)
        p.drawText(text_rect, int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignCenter), self.current_text)
        p.end()
