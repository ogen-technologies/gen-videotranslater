"""Décorations de fenêtre, navigation et dialogues de l'atelier."""

from PyQt6.QtCore import QPoint, QRectF, QSize, Qt
from PyQt6.QtGui import QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QMenu,
    QVBoxLayout,
    QWidget,
)

from videofr import VERSION_LABEL, __license__
from videofr.atelier import BASE

from .interface import button, icon_button, label, panel
from .theme import color, icon, style_property

PAGES = (
    ("Vidéo", "Préparer la vidéo", "video"),
    ("Traduction", "Relire la traduction", "captions"),
    ("Voix", "Voix et clonage", "Mic"),
    ("Écoute", "Comparer la VO et la VF", "headphones"),
    ("Export", "Créer la vidéo finale", "Download"),
)


def mark():
    """Signature de VideoFR, une forme d'onde dans un cadre de cinéma."""
    image = QPixmap(96, 96)
    image.fill(Qt.GlobalColor.transparent)
    image.setDevicePixelRatio(3)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(color("light"), 1.4))
    p.drawRoundedRect(1, 1, 30, 30, 10, 10)
    p.setPen(QPen(color("accent"), 2, cap=Qt.PenCapStyle.RoundCap))
    for k, height in enumerate((2, 6, 9, 4, 2)):
        p.drawLine(8 + k * 4, 16 - height, 8 + k * 4, 16 + height)
    p.end()
    return image


class DragBar(QWidget):
    """Confier le déplacement et l'ancrage au compositeur du bureau."""

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemMove()
        else:
            super().mousePressEvent(event)

    def toggle_max(self):
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_max()


class Grip(QWidget):
    """Petite zone de redimensionnement qui n'intercepte que le bord de la fenêtre."""

    def __init__(self, window, edges, cursor):
        super().__init__(window)
        self.edges = edges
        self.setCursor(cursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().windowHandle().startSystemResize(self.edges)

    @staticmethod
    def create(window):
        edge, cur = Qt.Edge, Qt.CursorShape
        left, right, top, bottom = edge.LeftEdge, edge.RightEdge, edge.TopEdge, edge.BottomEdge
        return [
            Grip(window, edges, cursor)
            for edges, cursor in (
                (top, cur.SizeVerCursor),
                (bottom, cur.SizeVerCursor),
                (left, cur.SizeHorCursor),
                (right, cur.SizeHorCursor),
                (top | left, cur.SizeFDiagCursor),
                (top | right, cur.SizeBDiagCursor),
                (bottom | left, cur.SizeBDiagCursor),
                (bottom | right, cur.SizeFDiagCursor),
            )
        ]

    @staticmethod
    def place(window):
        w, h = window.width(), window.height()
        for grip, rect in zip(
            window.grips,
            (
                (0, 0, w, 5),
                (0, h - 5, w, 5),
                (0, 0, 5, h),
                (w - 5, 0, 5, h),
                (0, 0, 9, 9),
                (w - 9, 0, 9, 9),
                (0, h - 9, 9, 9),
                (w - 9, h - 9, 9, 9),
            ),
            strict=True,
        ):
            grip.setGeometry(*rect)
            grip.setVisible(not window.isMaximized() and not window.isFullScreen())
            grip.raise_()


class TitleBar(DragBar):
    def __init__(self, window):
        super().__init__(window)
        self.grid = QGridLayout(self)
        self.grid.setSpacing(0)
        self.identity, layout = panel("plain", 0, 10, True)
        logo = label()
        logo.setPixmap(mark())
        layout.addWidget(logo)
        layout.addWidget(label("VideoFR", "brand"))
        self.identity.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.grid.addWidget(self.identity, 0, 0, Qt.AlignmentFlag.AlignLeft)
        self.steps, nav = panel("steps", 5, 0, True)
        self.group = QButtonGroup(self)
        self.nav = []
        for i, (name, description, symbol) in enumerate(PAGES):
            obj = window.btn(name, lambda i=i: window.go(i), "step")
            obj.setCheckable(True)
            obj.setIconSize(QSize(18, 18))
            obj.setIcon(icon(symbol, "muted"))
            obj.toggled.connect(
                lambda checked, obj=obj, sym=symbol: obj.setIcon(
                    icon(sym, "light" if checked else "muted")
                )
            )
            obj.setAccessibleName(f"Étape {i + 1}, {name}")
            obj.setToolTip(f"{description}   ·   Alt+{i + 1}")
            self.group.addButton(obj, i)
            self.nav.append(obj)
            nav.addWidget(obj)
        controls, actions = panel("plain", 0, 0, True)
        self.settings = icon_button("Settings2", "Options d’affichage", self.show_options, "chrome")
        self.options = QMenu(self)
        self.performance = self.options.addAction("Mode performance")
        self.performance.setCheckable(True)
        self.performance.setChecked(window.performance)
        self.performance.toggled.connect(window.set_performance)
        self.reduced = self.options.addAction("Réduire les mouvements")
        self.reduced.setCheckable(True)
        self.reduced.setChecked(window.reduced)
        self.reduced.toggled.connect(window.set_reduced)
        self.options.addSeparator()
        self.options.addAction("À propos de VideoFR", self.about)
        self.minimize = icon_button("Minus", "Réduire", window.showMinimized, "chrome")
        self.maximize = icon_button("max", "Agrandir", self.toggle_max, "chrome")
        self.close_btn = icon_button("X", "Fermer VideoFR", window.close, "close")
        for b in (self.settings, self.minimize, self.maximize, self.close_btn):
            actions.addWidget(b)
        self.grid.addWidget(controls, 0, 2, Qt.AlignmentFlag.AlignRight)
        self.grid.setColumnStretch(1, 1)
        self.compact = None

    def about(self):
        dialog = Dialog(self.window(), "À propos de VideoFR", 480, 340)
        dialog.box.addWidget(label(VERSION_LABEL, "title", True))
        dialog.box.addWidget(
            label("Traduction, sous-titrage et doublage local en français.", "info", True)
        )
        dialog.box.addWidget(
            label(
                f"Code sous licence {__license__}, sans garantie. Les modèles, polices et icônes ont leurs propres licences.",
                "muted",
                True,
            )
        )
        dialog.box.addStretch()
        dialog.box.addWidget(button("Lire la licence du code", lambda: self.license_text(dialog)))
        dialog.exec()
        dialog.deleteLater()

    @staticmethod
    def license_text(parent):
        from PyQt6.QtWidgets import QPlainTextEdit

        dialog = Dialog(parent, __license__, 680, 520)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setAccessibleName("Licence du code")
        try:
            text.setPlainText((BASE / "LICENSE").read_text(encoding="utf-8"))
        except OSError:
            text.setPlainText(
                "Licence indisponible. Consulter https://www.gnu.org/licenses/gpl-3.0.html"
            )
        dialog.box.addWidget(text)
        dialog.exec()
        dialog.deleteLater()

    def show_options(self):
        self.options.popup(self.settings.mapToGlobal(QPoint(0, self.settings.height())))

    def sync_max(self):
        maximized = self.window().isMaximized()
        desc = "Restaurer" if maximized else "Agrandir"
        self.maximize.setAccessibleName(desc)
        self.maximize.setToolTip(desc)
        self.maximize.setIcon(icon("restore" if maximized else "max"))

    def adapt(self, width):
        self.grid.setContentsMargins(12 if width < 680 else 28, 8, 8 if width < 680 else 16, 8)
        compact = width < 660
        if compact != self.compact:
            self.compact = compact
            self.grid.removeWidget(self.steps)
            if compact:
                self.grid.addWidget(self.steps, 1, 0, 1, 3, Qt.AlignmentFlag.AlignCenter)
            else:
                self.grid.addWidget(self.steps, 0, 1, Qt.AlignmentFlag.AlignCenter)
        small = width < 1020
        for step, (title, _, _) in zip(self.nav, PAGES, strict=True):
            step.setText("" if small else title)
            style_property(step, "small", small)


class Dialog(QDialog):
    def __init__(self, window, title, width, height):
        super().__init__(window, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setObjectName("dialog")
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(20, 12, 20, 20)
        self.box.setSpacing(12)
        top = DragBar()
        bar = QHBoxLayout(top)
        bar.setContentsMargins(0, 0, 0, 0)
        caption = label(title, "h")
        caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        bar.addWidget(caption, 1)
        bar.addWidget(icon_button("X", "Fermer", self.reject, "chrome"))
        self.box.addWidget(top)
        self.resize(width, height)
        self.grips = Grip.create(self)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(color("focus"))
        p.setBrush(color("surface"))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 28, 28)

    def showEvent(self, event):
        parent = self.parentWidget()
        self.resize(min(parent.width(), self.width()), min(parent.height(), self.height()))
        super().showEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        Grip.place(self)
