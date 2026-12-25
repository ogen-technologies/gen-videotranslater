"""Atelier de doublage PyQt6."""


def qt_available():
    """Sonde commune au lanceur et à l'installation, sans ouvrir de fenêtre."""
    try:
        from PyQt6 import QtGui, QtWidgets
    except ImportError:
        return False
    return (
        hasattr(QtWidgets, "QApplication") and b"svg" in QtGui.QImageReader.supportedImageFormats()
    )
