import os
import sys
import ctypes
from ctypes import wintypes

from PySide6 import QtGui, QtCore, QtWidgets
from PySide6.QtGui import QImage, QPixmap

import darkdetect
colorMode = 'dark' if darkdetect.isDark() else 'light'


def windows_high_contrast_enabled():
    """Return whether Windows High Contrast is enabled."""
    if sys.platform != 'win32':
        return False

    class HighContrast(wintypes.Structure):
        _fields_ = [
            ('cbSize', wintypes.UINT),
            ('dwFlags', wintypes.DWORD),
            ('lpszDefaultScheme', wintypes.LPWSTR),
        ]

    settings = HighContrast()
    settings.cbSize = ctypes.sizeof(settings)
    try:
        succeeded = ctypes.windll.user32.SystemParametersInfoW(
            0x0042, settings.cbSize, ctypes.byref(settings), 0
        )
    except (AttributeError, OSError):
        return False
    return bool(succeeded and settings.dwFlags & 0x00000001)


def popup_palette_colors():
    """Return legible popup colors, honoring the Windows contrast palette."""
    if windows_high_contrast_enabled():
        palette = QtWidgets.QApplication.palette()
        return {
            'panel': palette.color(QtGui.QPalette.ColorRole.Window).name(),
            'text': palette.color(QtGui.QPalette.ColorRole.WindowText).name(),
            'control': palette.color(QtGui.QPalette.ColorRole.Button).name(),
            'control_text': palette.color(QtGui.QPalette.ColorRole.ButtonText).name(),
            'border': palette.color(QtGui.QPalette.ColorRole.WindowText).name(),
            'hover': palette.color(QtGui.QPalette.ColorRole.Highlight).name(),
            'hover_text': palette.color(QtGui.QPalette.ColorRole.HighlightedText).name(),
            'focus': palette.color(QtGui.QPalette.ColorRole.Highlight).name(),
        }
    if colorMode == 'dark':
        return {
            'panel': '#232d3a', 'text': '#ffffff', 'control': '#263343',
            'control_text': '#ffffff', 'border': '#8292a6',
            'hover': '#3a4c61', 'hover_text': '#ffffff', 'focus': '#f4d35e',
        }
    return {
        'panel': '#f7f9fc', 'text': '#172b4d', 'control': '#f7f9fc',
        'control_text': '#172b4d', 'border': '#596b80',
        'hover': '#dce9f8', 'hover_text': '#10233c', 'focus': '#17437b',
    }


def resource_path(*parts):
    base_path = getattr(sys, '_MEIPASS', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base_path, *parts)

class UIUtils:
    @classmethod
    def clear_layout(cls, layout):
        """
        Clear the layout of all widgets.
        """
        while ((child := layout.takeAt(0)) != None):
            #If the child is a layout, delete it
            if child.layout():
                cls.clear_layout(child.layout())
                child.layout().deleteLater()
            else:
                child.widget().deleteLater()

    @classmethod
    def resize_and_round_image(cls, image, image_size = 100, rounding_amount = 50):
        image = image.scaledToWidth(image_size)
        clipPath = QtGui.QPainterPath()
        clipPath.addRoundedRect(0, 0, image_size, image_size, rounding_amount, rounding_amount)
        target = QImage(image_size, image_size, QImage.Format_ARGB32)
        target.fill(QtCore.Qt.GlobalColor.transparent)
        painter = QtGui.QPainter(target)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setClipPath(clipPath)
        painter.drawImage(0, 0, image)
        painter.end()
        targetPixmap = QPixmap.fromImage(target)
        return targetPixmap

    @classmethod
    def setup_window_and_layout(cls, base: QtWidgets.QWidget):
        # Set the window icon
        icon_path = resource_path('icons', 'app_icon.png')
        if os.path.exists(icon_path): base.setWindowIcon(QtGui.QIcon(icon_path))
        main_layout = QtWidgets.QVBoxLayout(base)
        main_layout.setContentsMargins(0, 0, 0, 0)
        base.background = ThemeBackground(base, 'gradient')
        main_layout.addWidget(base.background)


class ThemeBackground(QtWidgets.QWidget):
    """
    A custom widget that creates a background for the application based on the selected theme.
    """
    def __init__(self, parent=None, theme='gradient', is_popup=False, border_radius=0):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WA_StyledBackground, True)
        self.theme = theme
        self.is_popup = is_popup
        self.border_radius = border_radius

    def paintEvent(self, event):
        """
        Override the paint event to draw the background based on the selected theme.
        """
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)
        if self.is_popup and windows_high_contrast_enabled():
            palette = QtWidgets.QApplication.palette()
            painter.setBrush(palette.color(QtGui.QPalette.ColorRole.Window))
            painter.setPen(QtGui.QPen(
                palette.color(QtGui.QPalette.ColorRole.WindowText), 2
            ))
            painter.drawRoundedRect(
                QtCore.QRectF(1, 1, self.width() - 2, self.height() - 2),
                self.border_radius, self.border_radius
            )
            return
        if self.theme == 'gradient':
            if self.is_popup:
                # Keep popup content legible even when the image is missing,
                # partially transparent, or visually blends into the desktop.
                painter.setBrush(QtGui.QColor(35, 45, 58) if colorMode == 'dark'
                                 else QtGui.QColor(247, 249, 252))
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.drawRoundedRect(
                    QtCore.QRectF(0.5, 0.5, self.width() - 1, self.height() - 1),
                    self.border_radius, self.border_radius
                )
                background_image = QtGui.QPixmap(resource_path('background_popup_dark.png' if colorMode == 'dark' else 'background_popup.png'))
            else:
                background_image = QtGui.QPixmap(resource_path('background_dark.png' if colorMode == 'dark' else 'background.png'))
            # Adds a path/border using which the border radius would be drawn
            path = QtGui.QPainterPath()
            path.addRoundedRect(0, 0, self.width(), self.height(), self.border_radius, self.border_radius)
            painter.setClipPath(path)

            painter.drawPixmap(self.rect(), background_image)
            if self.is_popup:
                painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
                painter.setPen(QtGui.QPen(
                    QtGui.QColor(150, 165, 184) if colorMode == 'dark'
                    else QtGui.QColor(77, 96, 120), 1.5
                ))
                painter.drawRoundedRect(
                    QtCore.QRectF(0.75, 0.75, self.width() - 1.5, self.height() - 1.5),
                    self.border_radius, self.border_radius
                )
        else:
            if colorMode == 'dark':
                color = QtGui.QColor(35, 35, 35)  # Dark mode color
            else:
                color = QtGui.QColor(222, 222, 222)  # Light mode color
            brush = QtGui.QBrush(color)
            painter.setBrush(brush)
            pen = QtGui.QPen(QtGui.QColor(0, 0, 0, 0))
            pen.setWidth(0)
            painter.setPen(pen)
            painter.drawRoundedRect(QtCore.QRect(0, 0, self.width(), self.height()), self.border_radius, self.border_radius)
