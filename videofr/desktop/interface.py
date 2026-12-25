"""Composants communs des pages. Une ligne étroite devient une colonne sans recréer ses champs."""

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QPainter, QPen
from PyQt6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from videofr.qualite import DESCRIPTIONS, PROFILES
from videofr.texte import stamp

from .theme import color, font, icon


def label(text="", name="", wrap=False):
    obj = QLabel(text)
    obj.setTextFormat(Qt.TextFormat.PlainText)
    obj.setObjectName(name)
    obj.setWordWrap(wrap)
    obj.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if wrap:
        obj.setMinimumWidth(1)
    return obj


class SingleLine(QLabel):
    """Conserver le texte complet pour l'accessibilité et élider uniquement à la peinture."""

    def __init__(self, name="muted"):
        super().__init__()
        self.setObjectName(name)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumHeight(20)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(self.palette().windowText().color())
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)


def button(text, fn, name="", symbol=""):
    b = QPushButton(text)
    b.setObjectName(name)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if symbol:
        b.setIconSize(QSize(18, 18))
        b.setIcon(
            icon(
                symbol, "on_accent" if name == "primary" else "light" if name == "minor" else "ink"
            )
        )
    b.clicked.connect(lambda: fn())
    return b


def icon_button(symbol, description, fn, style="circle"):
    obj = button("", fn, style, symbol)
    obj.setAccessibleName(description)
    obj.setToolTip(description)
    obj.setFixedSize(44, 44)
    return obj


def choices(items=()):
    obj = QComboBox()
    obj.setItemDelegate(QStyledItemDelegate(obj))
    # La fenêtre du menu a son propre cadre natif, distinct de la liste thémée.
    popup = obj.view().window()
    popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    popup.setObjectName("choices")
    popup.setStyleSheet("QFrame#choices { background: transparent; border: none; }")
    for data, title in items:
        obj.addItem(title, data)
    return obj


def select(box, data):
    i = box.findData(data)
    if i < 0:
        raise ValueError(f"Choix indisponible — {data}")
    box.setCurrentIndex(i)


def seconds(lo=0, hi=360000):
    obj = QDoubleSpinBox()
    obj.setDecimals(3)
    obj.setSingleStep(0.1)
    obj.setRange(lo, hi)
    obj.setSuffix(" s")
    obj.setKeyboardTracking(False)
    obj.setMinimumWidth(132)
    return obj


def panel(name="sheet", pad=20, space=12, row=False):
    widget = QWidget()
    widget.setObjectName(name)
    box = (QHBoxLayout if row else QVBoxLayout)(widget)
    box.setContentsMargins(pad, pad, pad, pad)
    box.setSpacing(space)
    return widget, box


class Row(QBoxLayout):
    def __init__(self, threshold, spacing):
        super().__init__(QBoxLayout.Direction.LeftToRight)
        self.threshold = threshold
        self.setSpacing(spacing)

    def adapt(self, width):
        direction = QBoxLayout.Direction
        self.setDirection(
            direction.TopToBottom if width < self.threshold else direction.LeftToRight
        )


def line(layout, *items, threshold=680, gap=8):
    box = Row(threshold, gap)
    for it in items:
        if it is None:
            box.addStretch()
        elif isinstance(it, tuple):
            box.addWidget(*it)
        elif isinstance(it, str):
            box.addWidget(label(it, "field"))
        else:
            box.addWidget(it)
    layout.addLayout(box)
    return box


def fields(layout, *items, threshold=770):
    row = Row(threshold, 16)
    for title, obj in items:
        v = QVBoxLayout()
        v.setSpacing(6)
        name = label(title, "field")
        name.setBuddy(obj)
        if not obj.accessibleName():
            obj.setAccessibleName(title)
        v.addWidget(name)
        v.addWidget(obj)
        row.addLayout(v, 1)
    layout.addLayout(row)


def wrap_choice(widget, width):
    """Qt ne renvoie pas spontanément les libellés de cases à la ligne."""
    text = widget.accessibleName() or widget.text()
    widget.setAccessibleName(text)
    lines = []
    for word in text.split():
        if not lines or widget.fontMetrics().horizontalAdvance(lines[-1] + " " + word) > width:
            lines.append(word)
        else:
            lines[-1] += " " + word
    widget.setText("\n".join(lines))


def tc(s):
    name = stamp(s)[:-4]
    return name.removeprefix("00:")


class ProfileOption(QRadioButton):
    """Sélecteur accessible au clavier. Chaque option précise le travail effectué."""

    def __init__(self, mode, i):
        super().__init__(PROFILES[mode])
        self.rank = i
        self.mode = mode
        self.detail = ("Timbre seul", "Timbre et intonation", "Deux prises comparées")[i]
        self.setAccessibleName(PROFILES[mode] + ", " + self.detail)
        self.setToolTip(DESCRIPTIONS[mode])
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(61)
        self.initial = self.detail

    def minimumSizeHint(self):
        return QSize(125, 61)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = self.isChecked()
        active = self.hasFocus() or self.underMouse()
        p.setBrush(color("selected" if selected else "surface" if active else "input"))
        p.setPen(
            QPen(
                color("light" if active else "focus" if selected else "surface"), 2 if active else 1
            )
        )
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 14, 14)
        gap = 16
        if self.width() >= 232:
            for i in range(3):
                tone = ("accent" if selected else "muted") if i <= self.rank else "focus"
                p.setPen(QPen(color(tone), 3, cap=Qt.PenCapStyle.RoundCap))
                p.drawLine(18 + i * 6, 39, 18 + i * 6, 33 - i * 6)
            gap = 44
        p.setFont(font(15, 600))
        p.setPen(color("light" if selected else "ink"))
        p.drawText(gap, 25, self.text())
        p.setFont(font(13))
        p.setPen(color("muted"))
        p.drawText(
            gap,
            45,
            p.fontMetrics().elidedText(
                self.detail, Qt.TextElideMode.ElideRight, self.width() - gap - 8
            ),
        )
        x = self.width() - 22
        p.setPen(QPen(color("accent" if selected else "dim"), 1.5))
        p.drawEllipse(x - 8, 12, 16, 16)
        if selected:
            p.setBrush(color("accent"))
            p.drawEllipse(x - 4, 16, 8, 8)


class Profiles(QWidget):
    chosen = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.options = {}
        self.group = QButtonGroup(self)
        box = Row(710, 8)
        self.setLayout(box)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(8)
        for i, mode in enumerate(PROFILES):
            obj = ProfileOption(mode, i)
            box.addWidget(obj, 1)
            self.options[mode] = obj
            self.group.addButton(obj)
        self.group.buttonClicked.connect(lambda button: self.chosen.emit(button.mode))
        self.select("rapide")

    def current(self):
        return self.group.checkedButton().mode

    def select(self, mode):
        self.options[mode].setChecked(True)

    def available(self, modes):
        for mode, option in self.options.items():
            ready = mode in modes
            option.detail = (
                f"Écouter · {modes[mode]:.2f} s".replace(".", ",") if ready else option.initial
            )
            option.setAccessibleDescription(option.detail)
            option.update()
