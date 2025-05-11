import logging
logger = logging.getLogger(__name__)

import os
from PyQt5 import QtWidgets, QtGui, QtCore
from .viewer import TopologyViewer
from .workers import TopologyWorker


class Form(QtWidgets.QWidget):
    """UI Form class."""

    def __init__(self, parent=None, **kwargs):
        """
        Initialize the UI form.

        Args:
            parent (QWidget): Parent widget.
            **kwargs: Additional arguments for customization or metadata.
        """
        super().__init__(parent)
        self.kwargs = kwargs
        self.session = kwargs.get("session")

        self.output_dir = os.path.join(self.kwargs.get("output_dir"),
                                       os.path.basename(os.path.dirname(__file__).upper()))
        os.makedirs(self.output_dir, exist_ok=True)

        self.PATH_ASSETS  = os.path.join(os.path.dirname(__file__), "assets")
        self.layout = QtWidgets.QVBoxLayout(self)
        self.layout.setContentsMargins(5, 5, 5, 5)
        self.layout.setSpacing(5)
        self.setup_top_controls()

        self.viewer = TopologyViewer(self)
        self.layout.addWidget(self.viewer)

        self.setup_bottom_controls()

    def setup_top_controls(self):
        """Creates and sets up top control buttons (create, load, save, export)."""
        top_layout = QtWidgets.QHBoxLayout()
        top_layout.setContentsMargins(5, 5, 5, 5)
        top_layout.setSpacing(5)

        buttons = [
            ("add-file", "Create Topology", self.create_topology),
            ("open", "Load Topology", self.load_topology),
            ("save", "Save Topology", self.save_topology),
            ("pitcher", "Export as Image", self.take_snapshot),
        ]

        for icon, tooltip, slot in buttons:
            btn = QtWidgets.QPushButton()
            btn.setIcon(self.get_icon(icon))
            btn.setToolTip(tooltip)
            btn.clicked.connect(slot)
            top_layout.addWidget(btn)

        top_layout.addStretch()
        self.layout.addLayout(top_layout)

    def setup_bottom_controls(self):
        """Creates and sets up bottom control buttons (zoom and fit view)."""
        bottom_layout = QtWidgets.QHBoxLayout()
        bottom_layout.setContentsMargins(5, 5, 5, 5)
        bottom_layout.setSpacing(5)
        bottom_layout.addStretch()

        buttons = [
            ("zoom-in", "Zoom In", self.viewer.zoom_in),
            ("zoom-out", "Zoom Out", self.viewer.zoom_out),
            ("zoom-to-fit", "Fit to View", self.viewer.fit_to_view),
        ]

        for icon, tooltip, slot in buttons:
            btn = QtWidgets.QPushButton()
            btn.setIcon(self.get_icon(icon))
            btn.setToolTip(tooltip)
            btn.clicked.connect(slot)
            bottom_layout.addWidget(btn)

        bottom_layout.addStretch()
        self.layout.addLayout(bottom_layout)

    def create_topology(self):
        """Prompts for IPs and generates the network topology."""
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowIcon(self.get_icon("add-file"))
        dialog.setWindowTitle("Create Topology")
        dialog.setWindowFlags(dialog.windowFlags() & ~QtCore.Qt.WindowContextHelpButtonHint)
        dialog.resize(300, 400)

        layout = QtWidgets.QVBoxLayout(dialog)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(5)
        layout.addWidget(QtWidgets.QLabel("Enter one device IP per line:"))
        text_edit = QtWidgets.QTextEdit()
        layout.addWidget(text_edit)

        # Create button at the bottom-right
        button_layout = QtWidgets.QHBoxLayout()
        button_layout.setContentsMargins(0, 0, 0, 0)
        create_button = QtWidgets.QPushButton("Create")
        create_button.setFixedSize(100, 25)
        button_layout.addStretch()
        button_layout.addWidget(create_button)
        layout.addLayout(button_layout)

        def on_create():
            """Handles creating topology based on user input IPs."""
            self.device_list = [line.strip() for line in text_edit.toPlainText().splitlines() if line.strip()]
            if not self.device_list:
                QtWidgets.QMessageBox.warning(dialog, "Input Error", "Please enter at least one device IP.")
                return

            # This starts the loading process and shows the loader
            self.viewer.show_loader()

            # Set up and start the worker for collecting topology data
            self.worker = TopologyWorker(self)
            self.worker.topology_ready.connect(self.viewer.create_topology)
            self.worker.status_message.connect(self.viewer.loader_message.setText)
            self.worker.finished.connect(self.viewer.loader_widget.deleteLater)
            self.worker.start()

            # Close the dialog after starting the worker
            dialog.accept()

        create_button.clicked.connect(on_create)
        dialog.exec_()

    def load_topology(self):
        """Loads a topology from a JSON file."""
        logger.info("Loading topology from file...")
        file_path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open Topology",
                                                             os.path.join(self.output_dir, "topology.json"),
                                                             "JSON Files (*.json)")
        if file_path:
            self.viewer.load_topology(file_path)
            logger.info(f"Topology loaded from {file_path}")

    def save_topology(self):
        """Saves the current topology to a JSON file."""
        logger.info("Saving topology to file...")

        file_path, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save Topology",
                                                             os.path.join(self.output_dir, "topology.json"),
                                                             "JSON Files (*.json)")
        if file_path:
            self.viewer.save_topology(file_path)
            logger.info(f"Topology saved to {file_path}")

    def take_snapshot(self):
        """Exports the current topology scene as a PNG image with padding."""
        logger.info("Exporting scene as image...")
        file_path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Export Image",
            os.path.join(self.output_dir, "visnet_snapshot.png"),
            "PNG Files (*.png)"
        )
        if not file_path:
            return

        # Get the bounding rect of all items and pad it
        rect = self.viewer.scene.itemsBoundingRect()
        padding = 50
        padded_rect = rect.adjusted(-padding, -padding, padding, padding)

        # Create an image large enough to fit the padded bounding rect
        image = QtGui.QImage(padded_rect.size().toSize(), QtGui.QImage.Format_ARGB32)
        image.fill(QtCore.Qt.white)

        # Render the scene from the padded bounding rect
        painter = QtGui.QPainter(image)
        self.viewer.scene.render(painter, target=QtCore.QRectF(image.rect()), source=padded_rect)
        painter.end()

        image.save(file_path)
        logger.info(f"Scene exported to {file_path}")

    def get_icon(self, filename):
        """Load an icon from the assets directory."""
        icon_path = os.path.join(self.PATH_ASSETS, f"{filename}.ico")
        icon = QtGui.QIcon()
        icon.addPixmap(QtGui.QPixmap(icon_path), QtGui.QIcon.Mode.Normal, QtGui.QIcon.State.Off)
        return icon
