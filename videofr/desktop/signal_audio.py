"""Décodage sur fenêtre courte et édition non destructive de l'extrait vocal."""

from array import array

from PyQt6.QtCore import QProcess, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QWidget

from videofr.texte import stamp

from .theme import color, font


class Wave(QWidget):
    selection = pyqtSignal(float, float)
    level = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(112)
        self.setMaximumHeight(180)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setToolTip(
            "Glisser la zone bleue pour la déplacer ou un bord pour ajuster le début ou la fin."
        )
        self.setAccessibleName("Forme d’onde de la piste locale")
        self.start, self.duration, self.left, self.span, self.limit = 0, 0, 0, 1, 1
        self.request = None
        self.samples = []
        self.bars = []
        self.reason = ""
        self.proc = QProcess(self)
        self.proc.finished.connect(self.decoded)
        self.proc.errorOccurred.connect(self.error)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.decode)
        self.edge = None
        self.zoomed = False
        self.playhead = None
        self.level_timer = QTimer(self)
        self.level_timer.setSingleShot(True)
        self.level_timer.timeout.connect(self.measure)

    def show_region(self, path, track, start, size, limit, center=False):
        self.start, self.duration, self.limit = start, size, limit
        if (
            center
            or not self.request
            or self.request[:2] != (path, track)
            or start < self.left
            or start + size > self.left + self.span + 0.001
        ):
            self.span = max(0.01, min(size + 3 if self.zoomed else 32, limit))
            self.left = max(0, min(start + size / 2 - self.span / 2, limit - self.span))
            job = (path, track, round(self.left, 3), self.span)
            if job != self.request:
                self.request = job
                self.samples = []
                self.bars = []
                self.reason = "Lecture du signal…"
                self.timer.start(110)
        self.level_timer.start(100)
        self.update()

    def measure(self):
        if not self.samples:
            self.level.emit("")
            return
        start = max(0, round((self.start - self.left) * 4000))
        segment = self.samples[start : start + round(self.duration * 4000)]
        peak = max(map(abs, segment), default=0)
        if peak < 100:
            self.level.emit("Signal très faible. Choisir un autre passage.")
        elif sum(abs(s) >= 32760 for s in segment) > 0.002 * len(segment):
            self.level.emit("Pics saturés. Essayer un passage moins fort.")
        else:
            self.level.emit("")

    def decode(self):
        if self.proc.state() != QProcess.ProcessState.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(500)
        self.active = self.request
        path, track, left, span = self.request
        self.proc.start(
            "ffmpeg",
            [
                "-nostdin",
                "-v",
                "error",
                "-ss",
                str(left),
                "-i",
                str(path),
                "-t",
                str(span),
                "-map",
                f"0:a:{track}",
                "-af",
                "aresample=async=1:first_pts=0",
                "-ac",
                "1",
                "-ar",
                "4000",
                "-f",
                "s16le",
                "-",
            ],
        )

    def error(self, *_):
        self.reason = "Signal indisponible. Vérifier la piste audio."
        self.level.emit(self.reason)
        self.update()

    def decoded(self, code, _status):
        data = bytes(self.proc.readAllStandardOutput())
        if self.active != self.request:
            return
        if code or len(data) < 2:
            return self.error()
        self.samples = array("h", data)
        self.samples.extend([0] * max(0, round(self.span * 4000) - len(self.samples)))
        self.peak = max(200, max(map(abs, self.samples)))
        self.measure()
        self.update()

    def amplitudes(self, width):
        # Déplacer la tête de lecture ne doit pas reparcourir les 128 000 échantillons.
        if self.bars and self.bar_width == width:
            return self.bars
        n = len(self.samples)
        self.bar_width = width
        self.bars = [
            (
                i,
                max(map(abs, self.samples[i * n // width : (i + 3) * n // width]), default=0)
                / self.peak,
            )
            for i in range(0, width, 3)
        ]
        return self.bars

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        mid = (h - 24) // 2
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), 14, 14)
        p.setClipPath(path)
        p.fillRect(self.rect(), color("input"))
        x, y = [
            round((t - self.left) * w / self.span) for t in (self.start, self.start + self.duration)
        ]
        p.fillRect(x, 0, y - x, h - 24, color("selected"))
        p.setFont(font(12))
        ticks = 4 if w > 440 else 2
        for i in range(ticks + 1):
            pos = round(i * (w - 1) / ticks)
            p.setPen(color("surface"))
            p.drawLine(pos, 0, pos, h - 24)
            t = stamp(self.left + i * self.span / ticks)
            t = (t[:-2] if self.zoomed else t[:-4]).removeprefix("00:")
            p.setPen(color("muted"))
            tw = p.fontMetrics().horizontalAdvance(t)
            p.drawText(max(8, min(w - tw - 8, pos - tw // 2)), h - 7, t)
        if self.samples:
            for i, amplitude in self.amplitudes(w):
                val = max(1, round(amplitude * (mid - 8)))
                p.setPen(QPen(color("accent" if x <= i <= y else "dim"), 2))
                p.drawLine(i, mid - val, i, mid + val)
        else:
            p.setPen(color("ink"))
            p.drawText(
                self.rect(), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.reason
            )
        for pos in (x, y):
            p.fillRect(pos - 1, 0, 2, h - 24, color("light"))
            p.fillRect(pos - 4, 0, 8, 12, color("light"))
        if self.playhead is not None:
            pos = round((self.playhead - self.left) * w / self.span)
            p.fillRect(pos - 1, 0, 2, h - 24, color("ink"))
        p.end()

    def at(self, event):
        return min(
            self.left + self.span,
            max(self.left, self.left + event.position().x() * self.span / self.width()),
        )

    def mousePressEvent(self, event):
        t = self.at(event)
        margin = self.span * 12 / self.width()
        end = self.start + self.duration
        self.edge = self.hit(t, margin)
        self.offset = t - self.start if self.start < t < end else 0
        self.mouseMoveEvent(event)

    def hit(self, t, margin):
        if abs(t - self.start) < margin:
            return "start"
        if abs(t - self.start - self.duration) < margin:
            return "end"
        return "move"

    def mouseMoveEvent(self, event):
        if not self.edge:
            t = self.at(event)
            edge = self.hit(t, self.span * 12 / self.width())
            self.setCursor(
                Qt.CursorShape.SizeHorCursor
                if edge != "move"
                else Qt.CursorShape.OpenHandCursor
                if self.start < t < self.start + self.duration
                else Qt.CursorShape.CrossCursor
            )
        if not self.edge or self.limit < 3:
            return
        t = self.at(event)
        start, size = self.start, self.duration
        if self.edge == "start":
            end = start + size
            start = max(0, end - 20, min(end - 3, t))
            size = end - start
        elif self.edge == "end":
            size = max(3, min(20, self.limit - start, t - start))
        else:
            start = min(max(0, t - self.offset), self.limit - size)
        self.selection.emit(round(start, 3), round(size, 3))

    def mouseReleaseEvent(self, _event):
        self.edge = None

    def stop(self):
        self.timer.stop()
        self.level_timer.stop()
        if self.proc.state() != QProcess.ProcessState.NotRunning:
            self.proc.kill()
            self.proc.waitForFinished(1000)
