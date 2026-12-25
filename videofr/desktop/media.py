"""Vignette locale éphémère. L'ouverture de la vidéo ne dépend jamais de son décodage."""

import math

from PyQt6.QtCore import QPointF, QProcess, QRectF, Qt, QTimer
from PyQt6.QtGui import QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QWidget

from .theme import color


class Poster(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(264, 126)
        self.pixmap = QPixmap()
        self.process = QProcess(self)
        self.process.finished.connect(self.decoded)
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.process.kill)

    def load(self, project):
        self.stop()
        self.pixmap = QPixmap()
        self.update()
        self.process.start(
            "ffmpeg",
            [
                "-nostdin",
                "-v",
                "error",
                "-ss",
                str(min(2, project.length / 4)),
                "-threads",
                "1",
                "-i",
                str(project.source),
                "-map",
                "0:v:0",
                "-frames:v",
                "1",
                "-filter_threads",
                "1",
                "-vf",
                "scale=528:252:force_original_aspect_ratio=increase,crop=528:252",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "-",
            ],
        )
        self.timeout.start(4500)

    def decoded(self, code, status):
        self.timeout.stop()
        data = self.process.readAllStandardOutput()
        if code == 0 and status == QProcess.ExitStatus.NormalExit:
            self.pixmap.loadFromData(data, "JPEG")
            self.update()

    def stop(self):
        self.timeout.stop()
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(500)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.pixmap.isNull():
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(self.rect()), 16, 16)
            p.setClipPath(clip)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawPixmap(self.rect(), self.pixmap)
            return
        # Illustration abstraite de l'import, sans calcul de signal ni média d'exemple.
        p.setPen(QPen(color("focus"), 1.2))
        p.setBrush(color("input"))
        p.drawRoundedRect(27, 4, 210, 118, 16, 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color("selected"))
        for x in range(40, 225, 16):
            p.drawRoundedRect(x, 12, 9, 6, 2, 2)
            p.drawRoundedRect(x, 108, 9, 6, 2, 2)
        gradient = QLinearGradient(0, 0, self.width(), 0)
        for x, tone in [
            (0, "focus"),
            (0.35, "accent"),
            (0.56, "light"),
            (0.85, "accent"),
            (1, "focus"),
        ]:
            gradient.setColorAt(x, color(tone))
        p.setPen(QPen(gradient, 3, cap=Qt.PenCapStyle.RoundCap))
        for i in range(-26, 27):
            peak = math.exp(-(((i + 6) / 7) ** 2)) + 0.62 * math.exp(-(((i - 8) / 5) ** 2))
            height = 1.5 + peak * (22 + 14 * math.cos(1.7 * i))
            p.drawLine(QPointF(132 + i * 5, 63 - height), QPointF(132 + i * 5, 63 + height))
