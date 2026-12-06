"""Interaction with PipeWire and systemd (user commands only; never restarts pipewire/wireplumber)."""
import json
import subprocess

import numpy as np


def run(cmd, **kw):
    return subprocess.run(cmd, check=False, text=True, capture_output=True, **kw)


def dump():
    return json.loads(run(["pw-dump"]).stdout or "[]")


def node_names():
    return {((o.get("info") or {}).get("props") or {}).get("node.name") for o in dump()
            if o.get("type") == "PipeWire:Interface:Node"}


def node_id(name):
    for o in dump():
        p = (o.get("info") or {}).get("props") or {}
        if o.get("type") == "PipeWire:Interface:Node" and p.get("node.name") == name:
            return o["id"]
    return None


def has_consumers(node):
    """True if someone is reading from the source 'node'."""
    cur = None
    for line in run(["pw-link", "-o", "-l"]).stdout.splitlines():
        if not line.startswith(" "):
            cur = line.split(":")[0].strip()
        elif cur == node and "|->" in line:
            return True
    return False


def default_source():
    for line in run(["wpctl", "inspect", "@DEFAULT_AUDIO_SOURCE@"]).stdout.splitlines():
        if "node.name" in line:
            return line.split("=", 1)[1].strip().strip('"')
    return None


def unit_active(unit):
    return run(["systemctl", "--user", "is-active", unit]).stdout.strip() == "active"


def restart(unit):
    return run(["systemctl", "--user", "restart", unit])


class Recorder:
    """float32 stream from a PipeWire node (pw-record --raw): read(n) -> array (n, channels)."""

    def __init__(self, target, rate, channels, latency):
        self.ch = channels
        self.p = subprocess.Popen(["pw-record", "--target", target, "--rate", str(rate),
                                   "--channels", str(channels), "--format", "f32",
                                   "--latency", latency, "--raw", "-"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def read(self, n):
        need = n * self.ch * np.dtype(np.float32).itemsize
        buf = bytearray()
        while len(buf) < need:
            b = self.p.stdout.read(need - len(buf))
            if not b:
                return None
            buf += b
        return np.frombuffer(bytes(buf), np.float32).reshape(-1, self.ch)

    def close(self):
        self.p.terminate()
        try:
            self.p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.p.kill()
