import copy
import math
import random
import sys
from colorsys import hsv_to_rgb

import cv2
import numpy as np
from PyQt5 import QtWidgets, QtGui, QtCore
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import *


class ImageCentralLabel(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.drawing = False
        self.last_point = None
        self.editor = None

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.editor.image is not None:
            self.drawing = True
            self.last_point = (event.pos().x(), event.pos().y())
            self.editor.savePrevious()
            current_point = (event.pos().x(), event.pos().y())
            if self.last_point is not None:
                self.editor.draw_line(self.last_point, current_point)
                self.last_point = current_point
        if event.button() == Qt.RightButton and self.editor.image is not None:
            self.drawing = False
            self.editor.undo()

    def mouseMoveEvent(self, event):
        if self.drawing and self.editor.image is not None:
            current_point = (event.pos().x(), event.pos().y())
            if self.last_point is not None:
                self.editor.draw_line(self.last_point, current_point)
                self.last_point = current_point

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            current_point = (event.pos().x(), event.pos().y())
            if self.last_point is not None:
                self.editor.draw_line(self.last_point, current_point)
                self.last_point = current_point
            self.drawing = False
            self.last_point = None

    def wheelEvent(self, event):
        if self.editor.image is None:
            return

        mouse_pos = event.pos()
        mouse_x = mouse_pos.x() - self.editor.image_label.geometry().x()
        mouse_y = mouse_pos.y() - self.editor.image_label.geometry().y()

        label_width = self.editor.image_label.width()
        label_height = self.editor.image_label.height()
        rel_x = mouse_x / label_width
        rel_y = mouse_y / label_height
        zoom_increment = 0.1
        if event.angleDelta().y() > 0:
            self.editor.zoom_factor = min(self.editor.zoom_factor + zoom_increment, self.editor.max_zoom)
        else:
            self.editor.zoom_factor = max(self.editor.zoom_factor - zoom_increment, self.editor.min_zoom)

        self.editor.update_zoom_center(rel_x, rel_y)

        self.editor.apply_zoom()


class Editor(QtWidgets.QMainWindow):

    def __init__(self):
        super().__init__()
        self.central = QWidget()
        self.setMouseTracking(True)
        self.image = None
        f = open("stylesheet.style")
        self.setStyleSheet(f.read())
        self.zoom_factor = 1.0
        self.min_zoom = 1.0
        self.max_zoom = 5.0
        self.zoom_center = (0, 0)

        # Enable drag and drop functionality
        self.setAcceptDrops(True)

        self.drawing = False
        self.last_point = None
        self.brush_size = 5
        self.brush_color = (0, 0, 255)
        self.brush_shape = None
        self.reflection_count = 1
        self.rainbow_colors = self.generate_rainbow_colors()

        self.rainbow_color_index = 0
        self.rainbow_enabled = False

        self.cooldown = 0
        self.letter_index = 0

        self.setWindowTitle("PhotoBazaar")
        self.setWindowIcon(QtGui.QIcon("Pencil.png"))

        self.setGeometry(0, 0, 1920, 1080)
        self.main_layout = QHBoxLayout()
        self.main_widget = QWidget()
        self.main_widget.setLayout(self.main_layout)
        self.setCentralWidget(self.main_widget)

        self.main_layout.addWidget(self.create_leftMenu(), stretch=1)
        # self.main_widget.setStyleSheet('background-color: #FAF9F6')

        self.prev_image_label = QLabel()
        self.image_label = ImageCentralLabel()

        self.image_label.editor = self
        self.image_label.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)
        self.image_label.setSizePolicy(QtWidgets.QSizePolicy.Ignored, QtWidgets.QSizePolicy.Ignored)
        self.main_layout.addWidget(self.image_label, stretch=4)

        self.main_layout.addWidget(self.create_rightMenu(), stretch=1)
        self.previous_points = []

        self.create_menu()

        self.img_history = dict()
        self.img_history_index = 0
        self.showMaximized()

        self.load_image_from_file()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            file_path = url.toLocalFile()
            if file_path.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp')):
                try:
                    self.load_image(file_path)
                    event.acceptProposedAction()
                except Exception as e:
                    QtWidgets.QMessageBox.critical(self, "Error", f"Failed to load image: {e}")
            else:
                QtWidgets.QMessageBox.warning(self, "Unsupported Format", "Only image files are supported.")
                event.ignore()

    def paste_from_clipboard(self):
        clipboard = QApplication.clipboard()
        mime_data = clipboard.mimeData()
        if mime_data.hasImage():
            try:
                clipboard_image = clipboard.image()
                self.image = self.qimage_to_cv2(clipboard_image)
                self.display_image(self.image)
            except Exception as e:
                QtWidgets.QMessageBox.critical(self, "Error", f"Failed to load image from clipboard: {e}")
        else:
            QtWidgets.QMessageBox.warning(self, "No Image", "Clipboard does not contain a valid image.")

    def qimage_to_cv2(self, qimage):
        """Convert QImage to OpenCV format."""
        qimage = qimage.convertToFormat(QtGui.QImage.Format.Format_RGBA8888)
        width, height = qimage.width(), qimage.height()
        ptr = qimage.bits()
        ptr.setsize(qimage.byteCount())
        arr = np.array(ptr, dtype=np.uint8).reshape((height, width, 4))
        return cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)

    # TODO: don't allow time travel into the future
    def history(func):
        def wrapper(self):
            self.img_history[self.img_history_index] = self.image
            self.img_history_index += 1
            self.display_image(self.image, self.prev_image_label)

            func(self)

        return wrapper

    def savePrevious(self):
        self.img_history[self.img_history_index] = self.image
        self.img_history_index += 1
        self.display_image(self.image, self.prev_image_label)

    def undo(self):

        self.img_history_index -= 1
        if self.img_history_index < 0:
            self.img_history_index = 0
        self.image = self.img_history[self.img_history_index]

        if self.img_history_index - 1 >= 0:
            self.display_image(self.img_history[self.img_history_index - 1], self.prev_image_label)

        if self.img_history:
            self.display_image(self.image)


    def redo(self):

        self.img_history_index += 1
        if self.img_history_index > len(self.img_history) - 1:
            self.img_history_index = len(self.img_history) - 1
        self.image = self.img_history[self.img_history_index]
        if self.img_history_index - 1 >= 0:
            self.display_image(self.img_history[self.img_history_index - 1], self.prev_image_label)

        if self.img_history:
            self.display_image(self.image)

    def create_leftMenu(self):
        left_layout = QVBoxLayout()
        top_spacer = QSpacerItem(50, self.main_widget.height() // 2 - 30, QSizePolicy.Minimum, QSizePolicy.Expanding)
        left_layout.addItem(top_spacer)

        self.brush_shape_combo = QComboBox()
        self.brush_shape_combo.addItem("Line")
        self.brush_shape_combo.addItem("Circle")
        self.brush_shape_combo.addItem("Square")
        self.brush_shape_combo.addItem("Spray Paint")
        self.brush_shape_combo.addItem("Scratch Paint")
        self.brush_shape_combo.addItem("Empty Square")
        self.brush_shape_combo.addItem("Empty Circle")
        self.brush_shape_combo.addItem("Star")
        self.brush_shape_combo.addItem("Text")

        self.brush_shape_combo.currentIndexChanged.connect(self.update_brush_shape)

        self.brush_size_slider = QSlider(Qt.Horizontal)
        self.brush_size_slider.setRange(1, 120)
        self.brush_size_slider.setValue(self.brush_size)
        self.brush_size_slider.valueChanged.connect(self.update_brush_size)

        self.reflections_slider = QSlider(Qt.Horizontal)
        self.reflections_slider.setRange(1, 120)
        self.reflections_slider.setValue(self.brush_size)
        self.reflections_slider.valueChanged.connect(self.update_reflection_count)

        self.draw_button = QPushButton("Brush Color")
        self.draw_button.clicked.connect(self.change_brush_color)
        self.rainbow_button = QPushButton("Rainbow Color")
        self.rainbow_button.clicked.connect(self.rainbow_brush_color)

        left_layout.addWidget(self.brush_shape_combo)

        left_layout.addWidget(QLabel("Brush Size"))
        left_layout.addWidget(self.brush_size_slider)

        left_layout.addWidget(QLabel("Reflections"))
        left_layout.addWidget(self.reflections_slider)

        self.text_input = QLineEdit(self)
        left_layout.addWidget(self.text_input)

        self.brush_shape_combo.currentIndexChanged.connect(self.update_brush_shape)

        left_layout.addWidget(self.draw_button)
        left_layout.addWidget(self.rainbow_button)

        left_layout.addStretch(1)

        left_widget = QWidget()
        left_widget.setLayout(left_layout)
        return left_widget

    def generate_rainbow_colors(self, steps=512):
        colors = []
        for i in range(steps):
            hue = i / steps  # normalizat
            rgb = [round(c * 255) for c in hsv_to_rgb(hue, 1.0, 1.0)]
            colors.append(tuple(rgb))
        return colors

    def update_brush_shape(self):
        brush_shape = self.brush_shape_combo.currentText()
        self.brush_shape = brush_shape
        if brush_shape == "Text":
            self.letter_index = 0
            self.text_tool_active = True
            self.text_input.setVisible(True)
        else:
            brush_shape = self.brush_shape_combo.currentText()
            self.brush_shape = brush_shape

    def update_brush_size(self):
        self.brush_size = self.brush_size_slider.value()

    def update_reflection_count(self):
        self.reflection_count = self.reflections_slider.value()

    def create_rightMenu(self):
        right_layout = QVBoxLayout()
        right_layout.addWidget(self.prev_image_label)
        # pixelate_button = QPushButton("Pixelate")
        # right_layout.addWidget(pixelate_button)
        right_layout.addStretch(1)

        right_widget = QWidget()
        right_widget.setLayout(right_layout)
        return right_widget

    def update_zoom_center(self, rel_x, rel_y):
        if self.image is None:
            return

        h, w = self.image.shape[:2]
        zoom_factor = self.zoom_factor

        visible_w = w / zoom_factor
        visible_h = h / zoom_factor

        new_center_x = self.zoom_center[0] + (rel_x - 0.5) * visible_w
        new_center_y = self.zoom_center[1] + (rel_y - 0.5) * visible_h

        self.zoom_center = (
            max(visible_w / 2, min(new_center_x, w - visible_w / 2)),
            max(visible_h / 2, min(new_center_y, h - visible_h / 2))
        )

    def apply_zoom(self):
        if self.image is None:
            return

        h, w = self.image.shape[:2]
        zoom_factor = self.zoom_factor

        visible_w = int(w / zoom_factor)
        visible_h = int(h / zoom_factor)

        center_x, center_y = self.zoom_center

        x1 = int(max(0, center_x - visible_w / 2))
        y1 = int(max(0, center_y - visible_h / 2))
        x2 = int(min(w, center_x + visible_w / 2))
        y2 = int(min(h, center_y + visible_h / 2))

        cropped_img = self.image[y1:y2, x1:x2]

        zoomed_image = cv2.resize(cropped_img, (w, h), interpolation=cv2.INTER_LINEAR)

        self.display_image(zoomed_image)

    def change_brush_color(self):
        color = QColorDialog.getColor()
        if color.isValid():
            self.brush_color = (color.blue(), color.green(), color.red())
            self.rainbow_button.setStyleSheet("background-color : 1e1f22")
            self.draw_button.setStyleSheet("background-color : #444546")

            self.rainbow_enabled = False

    def rainbow_brush_color(self):
        self.rainbow_button.setStyleSheet("background-color : #444546")
        self.draw_button.setStyleSheet("background-color : 1e1f22")

        self.rainbow_enabled = True

    def create_menu(self):
        menubar = self.menuBar()
        file_menu = menubar.addMenu("File")

        open_action = QtWidgets.QAction("Open", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self.load_image_from_file)
        file_menu.addAction(open_action)

        paste_action = QtWidgets.QAction("Paste", self)
        paste_action.setShortcut("Ctrl+V")
        paste_action.triggered.connect(self.paste_from_clipboard)
        file_menu.addAction(paste_action)

        save_action = QtWidgets.QAction("Save", self)
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self.save_image)
        file_menu.addAction(save_action)

        undo_action = QtWidgets.QAction("Undo", self)
        undo_action.setShortcut("Ctrl+Z")
        undo_action.triggered.connect(self.undo)
        file_menu.addAction(undo_action)

        redo_action = QtWidgets.QAction("Redo", self)
        redo_action.setShortcut("Ctrl+Shift+Z")
        redo_action.triggered.connect(self.redo)
        file_menu.addAction(redo_action)

        exit_action = QtWidgets.QAction("Exit", self)
        exit_action.setShortcut("Ctrl+Q")
        exit_action.triggered.connect(QtWidgets.qApp.quit)
        file_menu.addAction(exit_action)

        edit_menu = menubar.addMenu("Edit")

        create_empty_action = QtWidgets.QAction("Empty", self)
        create_empty_action.setShortcut("Ctrl+Shift+N")
        create_empty_action.triggered.connect(self.create_empty)
        edit_menu.addAction(create_empty_action)

        hue_action = QtWidgets.QAction("Change Hue", self)
        hue_action.setShortcut("Ctrl+Shift+H")
        hue_action.triggered.connect(self.image_hue)
        edit_menu.addAction(hue_action)

        blur_action = QtWidgets.QAction("Blur", self)
        blur_action.setShortcut("Ctrl+Shift+B")
        blur_action.triggered.connect(self.image_blur)
        edit_menu.addAction(blur_action)

        sharpen_action = QtWidgets.QAction("Sharpen", self)
        sharpen_action.setShortcut("Ctrl+Shift+S")
        sharpen_action.triggered.connect(self.image_sharpen)
        edit_menu.addAction(sharpen_action)

        outline_action = QtWidgets.QAction("Outline", self)
        outline_action.setShortcut("Ctrl+Shift+O")
        outline_action.triggered.connect(self.image_outline)
        edit_menu.addAction(outline_action)

        pixalate_action = QtWidgets.QAction("Pixalate", self)
        pixalate_action.setShortcut("Ctrl+Shift+P")
        pixalate_action.triggered.connect(self.image_pixalate)
        edit_menu.addAction(pixalate_action)

        rotate_action = QtWidgets.QAction("Rotate", self)
        rotate_action.setShortcut("Ctrl+Shift+R")
        rotate_action.triggered.connect(self.image_rotate)
        edit_menu.addAction(rotate_action)

    def rotate_point(self, x, y, cx, cy, angle):
        sin_angle = math.sin(angle)
        cos_angle = math.cos(angle)
        translated_x = x - cx
        translated_y = y - cy
        rotated_x = translated_x * cos_angle - translated_y * sin_angle + cx
        rotated_y = translated_x * sin_angle + translated_y * cos_angle + cy
        return int(rotated_x), int(rotated_y)

    def draw_line(self, start_point, end_point):
        if self.image is None:
            return

        if self.rainbow_enabled:
            self.rainbow_color_index = (self.rainbow_color_index + 1) % len(self.rainbow_colors)
            self.brush_color = self.rainbow_colors[self.rainbow_color_index]

        label_width = self.image_label.width()
        label_height = self.image_label.height()
        img_height, img_width, _ = self.image.shape

        label_aspect = label_width / label_height
        img_aspect = img_width / img_height

        if label_aspect > img_aspect:
            displayed_height = label_height
            displayed_width = int(img_width * (label_height / img_height))
            offset_x = (label_width - displayed_width) // 2
            offset_y = 0
        else:
            displayed_width = label_width
            displayed_height = int(img_height * (label_width / img_width))
            offset_x = 0
            offset_y = (label_height - displayed_height) // 2

        scale_x = img_width / displayed_width
        scale_y = img_height / displayed_height

        start_x = int((start_point[0] - offset_x) * scale_x)
        start_y = int((start_point[1] - offset_y) * scale_y)
        end_x = int((end_point[0] - offset_x) * scale_x)
        end_y = int((end_point[1] - offset_y) * scale_y)

        start_x = max(0, min(img_width - 1, start_x))
        start_y = max(0, min(img_height - 1, start_y))
        end_x = max(0, min(img_width - 1, end_x))
        end_y = max(0, min(img_height - 1, end_y))

        copyimg = copy.deepcopy(self.image)

        center_x = img_width // 2
        center_y = img_height // 2
        angle_step = 2 * math.pi / self.reflection_count

        for i in range(self.reflection_count):
            angle = i * angle_step
            reflected_start_x, reflected_start_y = self.rotate_point(start_x, start_y, center_x, center_y, angle)
            reflected_end_x, reflected_end_y = self.rotate_point(end_x, end_y, center_x, center_y, angle)

            if self.brush_shape == "Circle":
                copyimg = cv2.circle(copyimg, (reflected_start_x, reflected_start_y), self.brush_size, self.brush_color,
                                     -1)
            elif self.brush_shape == "Square":
                square_size = self.brush_size
                copyimg = cv2.rectangle(copyimg,
                                        (reflected_start_x - square_size // 2, reflected_start_y - square_size // 2),
                                        (reflected_start_x + square_size // 2, reflected_start_y + square_size // 2),
                                        self.brush_color, -1)
            elif self.brush_shape == "Scratch Paint":
                for _ in range(random.randrange(0, 20)):
                    rand1 = random.randrange(-20, 20)
                    rand2 = random.randrange(-20, 20)
                    rand3 = random.randrange(-20, 20)
                    rand4 = random.randrange(-20, 20)
                    copyimg = cv2.line(copyimg, (reflected_start_x + rand1, reflected_start_y + rand2),
                                       (reflected_end_x + rand3, reflected_end_y + rand4),
                                       self.brush_color, self.brush_size, lineType=cv2.LINE_AA)
            elif self.brush_shape == "Spray Paint":
                radius = self.brush_size
                for _ in range(random.randrange(10, 30)):
                    angle = random.uniform(0, 2 * math.pi)
                    distance = random.uniform(0, radius)
                    rand_x = int(distance * math.cos(angle))
                    rand_y = int(distance * math.sin(angle))
                    spray_x = reflected_end_x + rand_x
                    spray_y = reflected_end_y + rand_y
                    copyimg = cv2.circle(copyimg, (spray_x, spray_y), 1, self.brush_color, -1)
            elif self.brush_shape == "Empty Square":
                square_size = self.brush_size
                copyimg = cv2.rectangle(copyimg,
                                        (reflected_start_x - square_size // 2, reflected_start_y - square_size // 2),
                                        (reflected_start_x + square_size // 2, reflected_start_y + square_size // 2),
                                        self.brush_color, 0)
            elif self.brush_shape == "Empty Circle":
                copyimg = cv2.circle(copyimg, (reflected_start_x, reflected_start_y), self.brush_size, self.brush_color,
                                     1)
            elif self.brush_shape == "Star":
                radius = self.brush_size
                inner_radius = radius // 2
                num_points = 5
                angle_step_star = math.pi / num_points
                points = []
                for j in range(2 * num_points):
                    r = radius if j % 2 == 0 else inner_radius
                    angle_star = j * angle_step_star
                    x = int(reflected_start_x + r * math.cos(angle_star))
                    y = int(reflected_start_y + r * math.sin(angle_star))
                    points.append((x, y))
                for j in range(len(points)):
                    pt1 = points[j]
                    pt2 = points[(j + 1) % len(points)]
                    copyimg = cv2.line(copyimg, pt1, pt2, self.brush_color, 1, lineType=cv2.LINE_AA)
            elif self.brush_shape == "Text":
                text_to_display = "?"
                if len(self.text_input.text()) > 0:
                    text_to_display = self.text_input.text()[self.letter_index]
                if self.cooldown % 2 == 0:
                    copyimg = cv2.putText(copyimg, text_to_display, (reflected_start_x, reflected_start_y),
                                          cv2.FONT_HERSHEY_SIMPLEX, self.brush_size // 15, self.brush_color, 2,
                                          cv2.LINE_AA)
                    self.letter_index += 1

                self.cooldown += 1
                if self.letter_index >= len(self.text_input.text()):
                    self.letter_index = 0

            else:
                copyimg = cv2.line(copyimg, (reflected_start_x, reflected_start_y), (reflected_end_x, reflected_end_y),
                                   self.brush_color, self.brush_size, lineType=cv2.LINE_AA)

        self.image = copyimg
        self.display_image(self.image)

    @history
    def image_hue(self):
        hsv_image = cv2.cvtColor(self.image, cv2.COLOR_BGR2HSV)
        brush_hsv = cv2.cvtColor(np.uint8([[self.brush_color]]), cv2.COLOR_BGR2HSV)
        hue_value = brush_hsv[0, 0, 0]
        hsv_image[:, :, 0] = hue_value
        self.image = cv2.cvtColor(hsv_image, cv2.COLOR_HSV2BGR)
        self.display_image(self.image)

    @history
    def image_blur(self):
        self.image = cv2.GaussianBlur(self.image, (7, 7), 0)
        self.display_image(self.image)

    @history
    def image_rotate(self):
        self.image = cv2.rotate(self.image, cv2.ROTATE_90_CLOCKWISE)
        self.display_image(self.image)

    @history
    def image_sharpen(self):
        kernel = np.array([[0, -1, 0],
                           [-1, 5, -1],
                           [0, -1, 0]])
        self.image = cv2.filter2D(self.image, -1, kernel)
        self.display_image(self.image)

    @history
    def image_outline(self):
        kernel = np.array([[-1, -1, -1],
                           [-1, 8, -1],
                           [-1, -1, -1]])
        temp = cv2.cvtColor(self.image, cv2.COLOR_BGR2GRAY)
        self.image = cv2.cvtColor(cv2.filter2D(temp, -1, kernel), cv2.COLOR_GRAY2BGR)
        self.display_image(self.image)

    @history
    def image_pixalate(self):

        height, width = self.image.shape[:2]
        w, h = (64, 64)
        result = cv2.resize(self.image, (w, h), interpolation=cv2.INTER_AREA)
        result = cv2.resize(result, (width, height), interpolation=cv2.INTER_AREA)
        self.image = result
        self.display_image(self.image)

    def create_empty(self):
        blank_img = np.zeros((1080, 1920, 3), np.uint8)
        self.image = blank_img
        self.display_image(self.image)

    def load_image_from_file(self):
        options = QtWidgets.QFileDialog.Options()
        filename, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open Image", "",
                                                            "Image Files (*.png *.jpg *.jpeg *.bmp);;All Files (*)",
                                                            options=options)
        if filename:
            self.load_image(filename)

    def load_image(self, filename):
        self.image = cv2.imread(filename)
        if self.image is None:
            QtWidgets.QMessageBox.critical(self, "Error", "Failed to load image.")
            return
        self.display_image(self.image)

    def display_image(self, img, target=None):
        img_rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        height, width, channel = img_rgb.shape
        bytes_per_line = 3 * width
        q_img = QtGui.QImage(img_rgb.data, width, height, bytes_per_line, QtGui.QImage.Format_RGB888)
        pixmap = QtGui.QPixmap.fromImage(q_img)

        # self.image_label.setPixmap(pixmap)
        if target is not None:
            target.setPixmap(pixmap.scaled(250, 250, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
        else:
            self.image_label.setPixmap(
                pixmap.scaled(self.image_label.size(), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))

        # self.image_label.setAlignment(Qt.AlignHCenter | Qt.AlignVCenter)

    def save_image(self):
        if self.image is None:
            QtWidgets.QMessageBox.warning(self, "Warning", "No image loaded.")
            return
        options = QtWidgets.QFileDialog.Options()
        filename, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save Image", "",
                                                            "PNG Files (*.png);;JPEG Files (*.jpg *.jpeg);;BMP Files (*.bmp)",
                                                            options=options)
        if filename:
            cv2.imwrite(filename, self.image)

    def resizeEvent(self, event):
        if self.image is not None:
            self.display_image(self.image)
        super().resizeEvent(event)


if __name__ == '__main__':
    app = QtWidgets.QApplication(sys.argv)
    editor = Editor()

    sys.exit(app.exec_())
