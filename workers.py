import logging
logger = logging.getLogger(__name__)

import os
import re
from threading import Lock
from concurrent.futures import ThreadPoolExecutor
from time import sleep

from PyQt5 import QtCore

from netcore import GenericHandler

class TopologyWorker(QtCore.QThread):
    """
    QThread to collect topology data from multiple devices in parallel.
    Emits structured node and link data for visualization.
    """
    topology_ready = QtCore.pyqtSignal(list, list)
    status_message = QtCore.pyqtSignal(str)

    def __init__(self, form):
        """
        Initialize the thread with form context and device list.
        """
        super().__init__()
        self.form = form
        self.devices = form.device_list
        self.nodes = {}
        self.links = []
        self.link_keys = set()
        self.lock = Lock()

    def run(self):
        """
        Executes data collection in parallel using ThreadPoolExecutor.
        Emits the final node and link topology after all devices are processed.
        """
        logger.info("TopologyWorker thread started")
        self.status_message.emit("Starting topology data collection...")

        with ThreadPoolExecutor(max_workers=8) as executor:
            futures = [executor.submit(self.collect, device) for device in self.devices]
            for future in futures:
                future.result()

        logger.info(f"Topology collection complete. Found {len(self.nodes)} nodes and {len(self.links)} links.")
        self.status_message.emit(f"Topology collection complete. {len(self.nodes)} nodes and {len(self.links)} links found.")
        self.topology_ready.emit(list(self.nodes.values()), self.links)

    def collect(self, device):
        """
        Connects to a device and collects inventory, CDP, MAC, and ARP data.
        Updates shared topology structures with nodes and links.
        """
        try:
            logger.info(f"Connecting to {device}")
            self.status_message.emit(f"Collecting data for {device}...")

            proxy = None
            if self.form.session.get("JUMPHOST_IP"):
                proxy = {
                    "hostname": self.form.session["JUMPHOST_IP"],
                    "username": self.form.session["JUMPHOST_USERNAME"],
                    "password": self.form.session["JUMPHOST_PASSWORD"],
                }

            conn = GenericHandler(
                hostname=device,
                username=self.form.session["NETWORK_USERNAME"],
                password=self.form.session["NETWORK_PASSWORD"],
                proxy=proxy,
                handler="NETMIKO"
            )

            hostname = conn.base_prompt
            
            inventory = conn.sendCommand("show inventory", autoParse=True)
            cdp = conn.sendCommand("show cdp neighbors", autoParse=True)
            mac_data = conn.sendCommand("show mac address", autoParse=True)
            arp = conn.sendCommand("show ip arp", autoParse=True)

            logger.info(f"{hostname}: Fetched inventory, CDP, MAC, ARP")

            chassis = next((i for i in inventory if i.get("name") == "Chassis"), {})
            model = chassis.get("pid", "Unknown Model")

            with self.lock:
                self.nodes[hostname] = {
                    "hostname": hostname,
                    "model": model,
                    "type": "user_input"
                }

            for neighbor in cdp:
                raw_to_device = neighbor.get("neighbor", "")
                to_device = re.split(r'\s*\(', raw_to_device)[0].strip()
                from_port = neighbor.get("local_interface")
                to_port = neighbor.get("remote_interface")

                with self.lock:
                    if to_device not in self.nodes:
                        self.nodes[to_device] = {
                            "hostname": to_device,
                            "model": neighbor.get("platform"),
                            "type": "cdp_neighbor"
                        }

                    key = tuple(sorted([(hostname, from_port), (to_device, to_port)]))
                    if key not in self.link_keys:
                        self.link_keys.add(key)
                        self.links.append({
                            "from_device": hostname,
                            "from_port": from_port,
                            "to_device": to_device,
                            "to_port": to_port
                        })

            logger.info(f"{hostname}: Processed {len(cdp)} CDP neighbors")

            arp_data = {
                entry.get("mac_address"): entry.get("ip_address")
                for entry in arp if entry.get("mac_address") and entry.get("ip_address")
            }

            for entry in mac_data:
                mac_address = entry.get("mac_address")
                interface = entry.get("ports")

                if not mac_address or not interface:
                    continue
                if any(x in interface.lower() for x in ["vlan", "po", "loopback", "sup-eth"]):
                    continue

                to_device = arp_data.get(mac_address, mac_address)

                with self.lock:
                    self.nodes[hostname]["type"] = "access_switch"
                    self.nodes[to_device] = {
                        "hostname": to_device,
                        "model": "N/A",
                        "parent": hostname,
                        "type": "endpoint"
                    }

                    key = tuple(sorted([(hostname, interface), (to_device, "N/A")]))
                    if key not in self.link_keys:
                        self.link_keys.add(key)
                        self.links.append({
                            "from_device": hostname,
                            "from_port": interface,
                            "to_device": to_device,
                            "to_port": "N/A"
                        })

            logger.info(f"{hostname}: Processed MAC/ARP mappings")
            self.status_message.emit(f"Finished {hostname} - {len(cdp)} CDP neighbors processed.")

        except Exception as e:
            msg = f"Error collecting data from {device}: {str(e)}"
            logger.error(msg, exc_info=True)
            self.status_message.emit(msg)
