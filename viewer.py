import logging
logger = logging.getLogger(__name__)

import os
import json
import networkx as nx
from PyQt5 import QtWidgets, QtCore, QtGui


class TopologyViewer(QtWidgets.QGraphicsView):
    """
    A QGraphicsView widget to visualize and interact with a network topology.
    Supports zooming, panning, saving/loading, and auto-layout.
    """

    def __init__(self, form):
        """
        Initializes the topology viewer and sets up the scene and interaction modes.

        Args:
            form: Parent widget for the view.
        """
        super().__init__(form)
        self.form = form
        self.setRenderHints(QtGui.QPainter.Antialiasing)
        self.setDragMode(QtWidgets.QGraphicsView.RubberBandDrag)

        self.scene = QtWidgets.QGraphicsScene(self)
        self.setScene(self.scene)

        self.resizeEvent()

        self.nodes_data = []
        self.links_data = []
        self.nodes = {}
        self.links = []

        self.graph = nx.Graph()
        self.scene.changed.connect(self.update_positions)

    def create_topology(self, nodes, links):
        """
        Creates and lays out nodes and links based on input data.

        Args:
            nodes (list): List of node data dictionaries.
            links (list): List of link data dictionaries.
        """

        self.loader_widget.deleteLater()

        self.nodes_data = nodes
        self.links_data = links

        self.graph.add_nodes_from(node['hostname'] for node in nodes)
        self.graph.add_edges_from((link['from_device'], link['to_device']) for link in links)

        pos = nx.spring_layout(self.graph, seed=42, k=0.5, iterations=100, scale=1)
        min_x = min(x for x, _ in pos.values())
        max_x = max(x for x, _ in pos.values())
        min_y = min(y for _, y in pos.values())
        max_y = max(y for _, y in pos.values())

        access_x_map, access_y = self._distribute_nodes("access_switch", self.scene_height * 0.4)
        cdp_x_map, cdp_y = self._distribute_nodes("cdp_neighbor", self.scene_height * 0.1)
        user_x_map, user_y = self._distribute_nodes("user_input", self.scene_height * 0.1)

        for node in nodes:
            if node.get("type") == "endpoint":
                continue

            hostname = node["hostname"]
            x, y = pos.get(hostname, (0, 0))

            if hostname in access_x_map:
                mapped_x, mapped_y = access_x_map[hostname], access_y
            elif hostname in cdp_x_map:
                mapped_x, mapped_y = cdp_x_map[hostname], cdp_y
            elif hostname in user_x_map:
                mapped_x, mapped_y = user_x_map[hostname], user_y
            else:
                norm_x = (x - min_x) / (max_x - min_x) if max_x > min_x else 0.5
                norm_y = (y - min_y) / (max_y - min_y) if max_y > min_y else 0.5
                mapped_x = norm_x * self.scene_width
                mapped_y = norm_y * (self.scene_height - 100)

            self.nodes[hostname] = Node(node, mapped_x, mapped_y, self)

        endpoint_x_map, endpoint_y = self._distribute_nodes("endpoint", self.scene_height * 0.9)
        for node in nodes:
            if node.get("type") != "endpoint":
                continue

            hostname = node["hostname"]
            x, _ = pos.get(hostname, (0, 0))
            mapped_x = endpoint_x_map.get(hostname, x * self.scene_width)
            self.nodes[hostname] = Node(node, mapped_x, endpoint_y, self)

        for link in links:
            self.links.append(Link(link, self.nodes, self.scene))

        QtCore.QTimer.singleShot(0, self._fit_scene)

    def _fit_scene(self):
        """
        Adjusts the view to fit the current scene contents.
        """
        rect = self.scene.itemsBoundingRect()
        rect.adjust(-50, -50, 50, 50)
        self.fitInView(rect, QtCore.Qt.KeepAspectRatio)

    def save_topology(self, filename):
        """
        Saves the current topology layout and data to a JSON file.

        Args:
            filename (str, optional): Name of the file to save the topology.
        """
        data = {
            "nodes": [node.save() for node in self.nodes.values()],
            "links": [link.save() for link in self.links],
        }
        with open(filename, "w") as f:
            json.dump(data, f, indent=4)

    def load_topology(self, filename):
        """
        Loads a topology from a JSON file and populates the scene.

        Args:
            filename (str, optional): Name of the file to load the topology from.
        """
        with open(filename, "r") as f:
            data = json.load(f)
        self.clear_topology()
        for node in data["nodes"]:
            self.nodes[node["hostname"]] = Node(node, node["x"], node["y"], self)
        for link in data["links"]:
            self.links.append(Link(link, self.nodes, self.scene))

    def clear_topology(self):
        """
        Removes all nodes and links from the viewer.
        """
        self.scene.clear()
        self.nodes.clear()
        self.links.clear()

    def _distribute_nodes(self, node_type, height_pos):
        """
        Calculates horizontal node distribution for a given type at a specific height.

        Args:
            node_type (str): The type of nodes to distribute (e.g., "endpoint").
            height_pos (float): The vertical position where nodes will be placed.

        Returns:
            dict, float: A map of node hostnames to x positions, and the y position.
        """
        nodes = [n for n in self.nodes_data if n.get('type') == node_type]
        x_map = {}
        if not nodes:
            return x_map, height_pos

        if node_type != "endpoint":
            nodes.sort(key=lambda n: n['hostname'])
            for i, node in enumerate(nodes):
                x = i * self.scene_width / (len(nodes) - 1) if len(nodes) > 1 else self.scene_width / 2
                x_map[node['hostname']] = x
        else:
            parent_map = {}
            for node in nodes:
                parent = node.get('parent')
                if parent:
                    parent_map.setdefault(parent, []).append(node)

            for parent, children in parent_map.items():
                children.sort(key=lambda n: n['hostname'])
                parent_node = self.nodes.get(parent)
                parent_x = parent_node.x if parent_node else self.scene_width / 2
                center_x = self.scene_width / 2
                direction = 1 if parent_x < center_x else -1

                for i, child in enumerate(children):
                    x_map[child['hostname']] = parent_x + i * 100 * direction

        return x_map, height_pos

    def update_positions(self):
        """
        Updates label and link positions relative to current node positions.
        """
        if not self.nodes:
            return

        layout_center = QtCore.QPointF(
            sum(n.pos().x() for n in self.nodes.values()) / len(self.nodes),
            sum(n.pos().y() for n in self.nodes.values()) / len(self.nodes)
        )

        for node in self.nodes.values():
            node.update_position(layout_center)

        for link in self.links:
            link.update_position()

    def show_loader(self):
        """Displays a loader GIF inside the viewer."""
        self.clear_topology()

        self.loader_widget = QtWidgets.QWidget()
        self.loader_widget.setStyleSheet("background: transparent;")
        self.loader_layout = QtWidgets.QHBoxLayout(self.loader_widget)
        self.loader_layout.setSpacing(10)
        self.loader_layout.addItem(
            QtWidgets.QSpacerItem(0, 0, QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Minimum))
        self.loader_message = QtWidgets.QLabel("Connecting...")
        self.loader_message.setAlignment(QtCore.Qt.AlignCenter)
        self.loader_layout.addWidget(self.loader_message)
        self.loader_label = QtWidgets.QLabel()
        self.loader_label.setAlignment(QtCore.Qt.AlignCenter)
        self.loader_movie = QtGui.QMovie(os.path.join(self.form.PATH_ASSETS, 'loading.gif'))
        self.loader_label.setMovie(self.loader_movie)
        self.loader_movie.start()
        self.loader_layout.addWidget(self.loader_label)

        self.loader_layout.addItem(
            QtWidgets.QSpacerItem(0, 0, QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Minimum))

        self.loader_proxy = QtWidgets.QGraphicsProxyWidget()
        self.loader_proxy.setWidget(self.loader_widget)
        self.loader_proxy.setPos(self.scene_width / 2 - self.loader_widget.width() / 2,
                                 self.scene_height / 2 - self.loader_widget.height() / 2)
        self.scene.addItem(self.loader_proxy)

    def zoom_in(self):
        """
        Zooms in the view.
        """
        self.scale(1.15, 1.15)

    def zoom_out(self):
        """
        Zooms out the view.
        """
        self.scale(1 / 1.15, 1 / 1.15)

    def fit_to_view(self):
        """
        Fits the entire topology into view.
        """
        self.fitInView(self.scene.itemsBoundingRect(), QtCore.Qt.KeepAspectRatio)

    def drawBackground(self, painter, rect):
        """
        Draws a dashed grid background for the scene.

        Args:
            painter (QPainter): The painter to draw with.
            rect (QRectF): The area of the scene to paint.
        """
        super().drawBackground(painter, rect)
        grid_size = 20
        pen = QtGui.QPen(QtGui.QColor(240, 240, 240), 1, QtCore.Qt.DashLine)
        painter.setPen(pen)

        left = int(rect.left()) - (int(rect.left()) % grid_size)
        top = int(rect.top()) - (int(rect.top()) % grid_size)
        right = int(rect.right())
        bottom = int(rect.bottom())

        for x in range(left, right, grid_size):
            painter.drawLine(x, top, x, bottom)
        for y in range(top, bottom, grid_size):
            painter.drawLine(left, y, right, y)

    def wheelEvent(self, event):
        """
        Zooms in or out using the mouse wheel.

        Args:
            event (QWheelEvent): The wheel event used for zooming.
        """
        zoom = 1.15 if event.angleDelta().y() > 0 else 1 / 1.15
        old_pos = self.mapToScene(event.pos())
        self.scale(zoom, zoom)
        delta = self.mapToScene(event.pos()) - old_pos
        self.translate(delta.x(), delta.y())

    def keyPressEvent(self, event):
        """
        Selects all items if Ctrl+A is pressed.
        """
        if event.key() == QtCore.Qt.Key_A and event.modifiers() & QtCore.Qt.ControlModifier:
            for node in self.nodes.values():
                node.setSelected(True)
            for link in self.links:
                link.setSelected(True)
            event.accept()
        else:
            super().keyPressEvent(event)

    def resizeEvent(self, event=None):
        """
        Updates internal scene dimensions when the viewer is resized.
        """
        super().resizeEvent(event)
        self.scene_width = self.width() * 0.8
        self.scene_height = self.height() * 0.8
        self.scene.setSceneRect(0, 0, self.scene_width, self.scene_height)


class Node(QtWidgets.QGraphicsItemGroup):
    """
    Represents a network node in the topology with icon and label, supporting movement and selection.
    """
    def __init__(self, node_data, x, y, viewer):
        """
        Initializes a node at the given position with visual and interactive elements.

        Args:
            node_data (dict): Data dictionary containing node information.
            x (float): Initial x position.
            y (float): Initial y position.
            viewer (TopologyViewer): The parent viewer instance.
        """
        super().__init__()
        self.name = node_data.get("hostname", "Unknown")
        self.model = node_data.get("model", "Unknown Model")
        self.type = node_data.get("type")
        self.viewer = viewer
        self.scene = viewer.scene
        self.links = []
        self.x = x
        self.y = y
        self.icon_item = None
        self.label_item = None

        self.setFlag(QtWidgets.QGraphicsItem.ItemIsMovable)
        self.setFlag(QtWidgets.QGraphicsItem.ItemIsSelectable)
        self.setFlag(QtWidgets.QGraphicsItem.ItemSendsGeometryChanges)

        self.create()
        self.setPos(x, y)
        self.setZValue(1)
        self.scene.addItem(self)

    def create(self):
        """
        Builds the node's graphical representation using icon and label.
        """
        icon_name = "desktop" if self.type == "endpoint" else "router"
        pixmap = self.viewer.form.get_icon(icon_name).pixmap(100, 100)
        self.icon_item = QtWidgets.QGraphicsPixmapItem(pixmap)
        self.icon_item.setTransformationMode(QtCore.Qt.SmoothTransformation)
        self.icon_item.setScale(0.3)
        self.addToGroup(self.icon_item)

        self.label_item = QtWidgets.QGraphicsTextItem(f"{self.name}\n{self.model}")
        self.label_item.setFont(QtGui.QFont("Segoe UI", 8))
        self.label_item.setDefaultTextColor(QtGui.QColor(0, 0, 0))
        self.addToGroup(self.label_item)

    def update_position(self, layout_center):
        """
        Updates the node's label position relative to the layout center.

        Args:
            layout_center (QPointF): The center of the layout.
        """
        x, y = self.pos().x(), self.pos().y()
        dx = x - layout_center.x()
        dy = y - layout_center.y()
        length = (dx ** 2 + dy ** 2) ** 0.5 or 1
        offset_x = (dx / length) * 60
        offset_y = (dy / length) * 60
        self.label_item.setPos(QtCore.QPointF(offset_x, offset_y))

    def get_center(self):
        """
        Returns the center point of the node's icon in scene coordinates.

        Returns:
            QPointF: The scene coordinates of the node's center.
        """
        return self.icon_item.mapToScene(self.icon_item.boundingRect().center())

    def save(self):
        """
        Serializes the node's data for saving.

        Returns:
            dict: A dictionary representing the node's data.
        """
        return {
            "hostname": self.name,
            "model": self.model,
            "type": self.type,
            "icon": "router.png",
            "x": self.x,
            "y": self.y
        }

    def paint(self, painter, option, widget):
        """
        Custom paint method to draw a selection rectangle around the icon_item.
        """
        if self.isSelected():
            icon_pos = self.icon_item.pos()
            icon_rect = self.icon_item.pixmap().rect()
            scale_factor = self.icon_item.scale()
            scaled_width = icon_rect.width() * scale_factor
            scaled_height = icon_rect.height() * scale_factor
            scaled_rect = QtCore.QRectF(icon_pos, QtCore.QSizeF(scaled_width, scaled_height))
            painter.drawRect(scaled_rect)
            return

        super().paint(painter, option, widget)


class Link(QtWidgets.QGraphicsItemGroup):
    """
    Represents a visual and logical connection between two nodes, showing interface names.
    """
    def __init__(self, link_data, node_map, scene):
        """
        Initializes a link between two nodes and adds it to the scene.

        Args:
            link_data (dict): Data dictionary containing link information.
            node_map (dict): A map of node hostnames to `Node` objects.
            scene (QGraphicsScene): The scene to add the link to.
        """
        super().__init__()
        self.link_data = link_data
        self.scene = scene

        self.iface1 = link_data['from_port']
        self.iface2 = link_data['to_port']
        self.node1 = node_map[link_data['from_device']]
        self.node2 = node_map[link_data['to_device']]

        self.edge_item = None
        self.label1 = self.label2 = None
        self.background1 = self.background2 = None

        self.create()
        self.node1.links.append(self)
        self.node2.links.append(self)
        self.scene.addItem(self)

    def create(self):
        """
        Draws the line and labels representing the link.
        """
        start = self.node1.get_center()
        end = self.node2.get_center()
        self.edge_item = QtWidgets.QGraphicsLineItem(QtCore.QLineF(start, end))
        self.edge_item.setPen(QtGui.QPen(QtCore.Qt.black, 2))
        self.edge_item.setZValue(0)
        self.addToGroup(self.edge_item)

        font = QtGui.QFont("Segoe UI", 6)

        self.label1 = QtWidgets.QGraphicsTextItem(self.iface1)
        self.label2 = QtWidgets.QGraphicsTextItem(self.iface2)
        self.label1.setFont(font)
        self.label2.setFont(font)
        self.label1.setDefaultTextColor(QtCore.Qt.darkBlue)
        self.label2.setDefaultTextColor(QtCore.Qt.darkBlue)

        self.background1 = QtWidgets.QGraphicsPathItem()
        self.background2 = QtWidgets.QGraphicsPathItem()
        self.background1.setBrush(QtGui.QColor("white"))
        self.background2.setBrush(QtGui.QColor("white"))
        self.background1.setPen(QtGui.QPen(QtCore.Qt.darkBlue, 2))
        self.background2.setPen(QtGui.QPen(QtCore.Qt.darkBlue, 2))

        self.addToGroup(self.background1)
        self.addToGroup(self.background2)
        self.addToGroup(self.label1)
        self.addToGroup(self.label2)

        self.update_position()

    def _rounded_rect_path(self, item):
        """
        Generates a rounded rectangle path matching a label's bounds.

        Args:
            item (QGraphicsItem): The item to calculate the bounding path for.

        Returns:
            QPainterPath: A path for a rounded rectangle around the item's bounds.
        """
        path = QtGui.QPainterPath()
        path.addRoundedRect(item.boundingRect(), 3, 3)
        return path

    def update_position(self):
        """
        Recalculates and updates link and label positions based on node locations.
        """
        start = self.node1.get_center()
        end = self.node2.get_center()
        self.edge_item.setLine(QtCore.QLineF(start, end))

        center1 = start
        center2 = end
        direction = (center2 - center1) * 0.2

        pos1 = center1 + direction + QtCore.QPointF(-20, -15)
        pos2 = center2 - direction + QtCore.QPointF(-20, -15)

        self.label1.setPos(pos1)
        self.label2.setPos(pos2)

        self.background1.setPath(self._rounded_rect_path(self.label1))
        self.background2.setPath(self._rounded_rect_path(self.label2))
        self.background1.setPos(pos1)
        self.background2.setPos(pos2)

    def save(self):
        """
        Serializes the link's data for saving.

        Returns:
            dict: A dictionary representing the link's data.
        """
        return {
            "from_device": self.node1.name,
            "to_device": self.node2.name,
            "from_port": self.iface1,
            "to_port": self.iface2
        }