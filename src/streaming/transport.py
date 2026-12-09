"""UDP application multicast: one datagram per child branch, no retransmissions."""

from collections import OrderedDict
import logging
from pathlib import Path
import re
import threading

from src.network.udp import UDPEndpoint
from src.streaming.packet import MAX_DATAGRAM, VideoPacket, controller_token, stream_token
from src.streaming.receiver import LiveReceiver


class VideoTransport:
    def __init__(self, node, host="0.0.0.0", port=6000, loss_log=None, on_frame=None):
        self.node = node
        self.host, self.port = host, port
        self.on_frame = on_frame
        self.on_stream_frame = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._plan = None
        self._plans = {}
        self._stream_names = {}
        self._started_streams = set()
        self._udp = None
        self.thread = None
        self._seen = OrderedDict()
        self.stats = dict(sent=0, received=0, forwarded=0, frames=0, lost_frames=0, rejected=0)
        safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", node.node_id)
        self.log_path = Path(loss_log or (Path("logs") / (safe_name + "-video.log")))
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log = logging.Logger("video." + node.node_id)
        self.handler = logging.FileHandler(self.log_path, encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        self.log.addHandler(self.handler)
        self.receiver = LiveReceiver(self._loss)
        self._receivers = {"default": self.receiver}

    def _loss(self, reason, first, last, received, total, stream_id="default"):
        self.stats["lost_frames"] += last - first + 1
        self.log.warning("FRAME_LOSS stream=%s reason=%s frames=%s..%s fragments=%s/%s",
                         stream_id, reason, first, last, received, total)

    def start(self):
        self._udp = UDPEndpoint(self.host, self.port)
        self.port = self._udp.port
        self.thread = threading.Thread(target=self._receive, daemon=True)
        self.thread.start()
        logging.info("[%s] Vídeo UDP em %s:%s; log: %s", self.node.node_id, self.host, self.port, self.log_path)

    def configure(self, plan):
        stream_id = plan.get("stream_id", "default")
        routing = self.node.routing_for(stream_id)
        if not routing or (routing.get("epoch"), routing.get("controller_id")) != (plan["epoch"], plan["controller_id"]):
            return
        with self._lock:
            previous = self._plans.get(stream_id)
            if stream_id not in self._receivers:
                self._receivers[stream_id] = LiveReceiver(lambda *args, sid=stream_id: self._loss(*args, stream_id=sid))
            if previous and (previous["epoch"], previous["controller_id"]) != (plan["epoch"], plan["controller_id"]):
                self._receivers[stream_id].discard("route_change")
                token = stream_token(stream_id)
                self._seen = OrderedDict((key, value) for key, value in self._seen.items() if key[0] != token)
            self._plans[stream_id] = dict(plan, stream_id=stream_id, role=routing["role"])
            self._stream_names[stream_token(stream_id)] = stream_id
            self._plan = self._plans.get(self.node.active_stream)

    def snapshot(self, stream_id=None):
        with self._lock:
            stream_id = stream_id or self.node.active_stream
            plan = self._plans.get(stream_id)
            routing = self.node.routing_for(stream_id)
            if not plan or not routing or (plan["epoch"], plan["controller_id"]) != (routing.get("epoch"), routing.get("controller_id")):
                return None
            return dict(plan)

    def _send(self, data, targets):
        count = 0
        for target in targets:
            try:
                self._udp.send(data, (target["host"], target["port"]))
                count += 1
            except OSError as exc:
                if not self._stop.is_set():
                    self.log.warning("UDP_SEND_DROP target=%s:%s error=%s", target["host"], target["port"], exc)
        with self._lock:
            self.stats["sent"] += count
        return count

    def publish(self, datagrams, plan):
        current = self.snapshot(plan.get("stream_id", "default"))
        if (not current or current["role"] != "server" or
                (current["epoch"], current["controller_id"]) != (plan["epoch"], plan["controller_id"])):
            return 0
        return sum(self._send(data, current["children"]) for data in datagrams)

    def _receive(self):
        while not self._stop.is_set():
            try:
                datagram = self._udp.receive(MAX_DATAGRAM + 1)
                if datagram is not None:
                    data, address = datagram
                    self._handle(data, address)
                with self._lock:
                    for receiver in self._receivers.values():
                        receiver.expire()
            except (OSError, ValueError) as exc:
                if not self._stop.is_set():
                    self.log.warning("UDP_RECEIVE_DROP error=%s", exc)

    def _handle(self, data, address):
        packet = VideoPacket.decode(data)
        stream_id = self._stream_names.get(packet.stream)
        plan = self.snapshot(stream_id) if stream_id is not None else None
        parent = plan.get("parent") if plan else None
        if (not parent or address != (parent["host"], parent["port"]) or
                packet.controller != controller_token(plan["controller_id"]) or packet.epoch != plan["epoch"]):
            with self._lock:
                self.stats["rejected"] += 1
            return
        key = (packet.stream, packet.session, packet.epoch, packet.frame, packet.fragment)
        with self._lock:
            if key in self._seen:
                return
            self._seen[key] = None
            if len(self._seen) > 8192:
                self._seen.popitem(last=False)
            self.stats["received"] += 1
            if plan["role"] == "client":
                result = self._receivers[stream_id].push(packet)
                if result:
                    self.stats["frames"] += 1
                    if stream_id not in self._started_streams:
                        self._started_streams.add(stream_id)
                        self.log.info("VIDEO_START stream=%s frame=%s bytes=%s", stream_id, result[0], len(result[1]))
            else:
                result = None
        if plan["role"] == "router" and packet.ttl > 1:
            count = self._send(packet.forwarded().encode(), plan["children"])
            with self._lock:
                self.stats["forwarded"] += count
        elif result:
            try:
                if self.on_stream_frame:
                    self.on_stream_frame(stream_id, *result)
                if self.on_frame and stream_id == self.node.active_stream:
                    self.on_frame(*result)
            except Exception as exc:
                self.log.warning("FRAME_CALLBACK_DROP frame=%s error=%s", result[0], exc)

    def stop(self):
        self._stop.set()
        if self.thread:
            self.thread.join()
        with self._lock:
            for receiver in self._receivers.values():
                receiver.discard("shutdown")
        if self._udp:
            self._udp.close()
        self.handler.close()
        self.log.removeHandler(self.handler)
