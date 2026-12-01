"""Inline connection cards; no native tooltip windows or account content."""
from PySide6.QtCore import Qt,Signal
from PySide6.QtWidgets import QWidget,QGridLayout,QVBoxLayout,QHBoxLayout,QLabel
from connection_health import CAPABILITIES,LABELS,REASONS,success_time
from ui_theme import SURFACE,BORDER,HEALTH_COLORS,MUTED,PRIMARY,SELECTED,ACCENT

class _HealthCard(QWidget):
    clicked=Signal(str)
    def __init__(self,key,parent=None):
        super().__init__(parent);self.key=key;self._actionable=False
        self.setObjectName('health_'+key);self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self._apply_style()
    def set_actionable(self,actionable):
        flag=bool(actionable)
        if self._actionable==flag:return
        self._actionable=flag
        self.setCursor(Qt.CursorShape.PointingHandCursor if flag else Qt.CursorShape.ArrowCursor)
        self._apply_style()
    def _apply_style(self):
        if self._actionable:
            self.setStyleSheet(
                f'QWidget#health_{self.key}{{background:{SURFACE};border:1px solid {ACCENT};border-radius:7px;}}'
                f'QWidget#health_{self.key}:hover{{background:{SELECTED};border:1px solid {PRIMARY};}}'
            )
        else:
            self.setStyleSheet(f'QWidget#health_{self.key}{{background:{SURFACE};border:1px solid {BORDER};border-radius:7px;}}')
    def mouseReleaseEvent(self,event):
        if self._actionable and event.button()==Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.key);event.accept();return
        super().mouseReleaseEvent(event)

class CapabilityPanel(QWidget):
    cardClicked=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent);grid=QGridLayout(self);grid.setContentsMargins(0,0,0,0);grid.setSpacing(6);self.labels={};self.cards={};self.action_labels={}
        for i,(key,title) in enumerate(CAPABILITIES.items()):
            card=_HealthCard(key);card.clicked.connect(self.cardClicked.emit)
            layout=QVBoxLayout(card);layout.setContentsMargins(8,6,8,6);layout.setSpacing(3)
            row=QHBoxLayout();name=QLabel(title);name.setStyleSheet('font-size:12px;font-weight:500;');row.addWidget(name)
            state=QLabel();state.setAlignment(Qt.AlignmentFlag.AlignRight|Qt.AlignmentFlag.AlignVCenter);row.addWidget(state);layout.addLayout(row)
            stamp=QLabel();stamp.setStyleSheet(f'font-size:11px;color:{MUTED};');layout.addWidget(stamp)
            detail=QLabel();detail.setWordWrap(True);detail.setStyleSheet('font-size:11px;');layout.addWidget(detail)
            action=QLabel();action.setWordWrap(True);action.setStyleSheet(f'font-size:11px;font-weight:600;color:{PRIMARY};');action.hide();layout.addWidget(action)
            self.labels[key]=(state,stamp,detail);self.cards[key]=card;self.action_labels[key]=action;grid.addWidget(card,i//2,i%2)
        self.set_snapshot({})
    def set_card_action(self,key,label=None):
        card=self.cards.get(key);action=self.action_labels.get(key)
        if card is None or action is None:return
        text=str(label or '').strip()
        card.set_actionable(bool(text))
        if text:action.setText(text);action.show()
        else:action.clear();action.hide()
    def set_snapshot(self,snapshot):
        for key,(state,stamp,detail) in self.labels.items():
            value=snapshot.get('capabilities',{}).get(key,{});status=value.get('state','unknown')
            state.setText(LABELS.get(status,'待检测'));state.setStyleSheet(f'font-size:11px;font-weight:500;color:{HEALTH_COLORS.get(status,MUTED)};')
            stamp.setText('最近成功 · '+success_time(value.get('last_success')))
            detail.setText(REASONS.get(value.get('code','starting'),REASONS['unavailable']))
