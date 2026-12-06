"""Minimal LADSPA host (ctypes) to process audio offline or live with the same plugins as the chain."""
import ctypes as C

import numpy as np

PORT_INPUT, PORT_OUTPUT, PORT_CONTROL, PORT_AUDIO = 0x1, 0x2, 0x4, 0x8


class _Desc(C.Structure):
    pass


_Desc._fields_ = [
    ("UniqueID", C.c_ulong), ("Label", C.c_char_p), ("Properties", C.c_int),
    ("Name", C.c_char_p), ("Maker", C.c_char_p), ("Copyright", C.c_char_p),
    ("PortCount", C.c_ulong), ("PortDescriptors", C.POINTER(C.c_int)),
    ("PortNames", C.POINTER(C.c_char_p)), ("PortRangeHints", C.c_void_p),
    ("ImplementationData", C.c_void_p),
    ("instantiate", C.CFUNCTYPE(C.c_void_p, C.POINTER(_Desc), C.c_ulong)),
    ("connect_port", C.CFUNCTYPE(None, C.c_void_p, C.c_ulong, C.POINTER(C.c_float))),
    ("activate", C.c_void_p),
    ("run", C.CFUNCTYPE(None, C.c_void_p, C.c_ulong)),
    ("run_adding", C.c_void_p), ("set_run_adding_gain", C.c_void_p),
    ("deactivate", C.c_void_p),
    ("cleanup", C.CFUNCTYPE(None, C.c_void_p)),
]

_libs = {}


class Plugin:
    """One plugin instance. controls: {port name: value}. Audio in float32 blocks."""

    def __init__(self, so_path, label, rate, controls, max_block):
        so_path = str(so_path)
        lib = _libs.get(so_path) or C.CDLL(so_path)
        _libs[so_path] = lib
        lib.ladspa_descriptor.restype = C.POINTER(_Desc)
        i = 0
        while True:
            d = lib.ladspa_descriptor(i)
            if not d:
                raise ValueError(f"label {label} not found in {so_path}")
            if d.contents.Label.decode() == label:
                break
            i += 1
        self.d = d.contents
        self.h = self.d.instantiate(d, rate)
        if not self.h:
            raise RuntimeError(f"cannot instantiate {label}")
        self.max_block = max_block
        self.audio_in, self.audio_out, self.ctl = [], [], {}
        self._bufs = []
        for p in range(self.d.PortCount):
            desc, name = self.d.PortDescriptors[p], self.d.PortNames[p].decode()
            if desc & PORT_AUDIO:
                buf = np.zeros(max_block, np.float32)
                (self.audio_in if desc & PORT_INPUT else self.audio_out).append(buf)
            else:
                buf = np.zeros(1, np.float32)
                self.ctl[name] = buf
            self._bufs.append(buf)
            self.d.connect_port(self.h, p, buf.ctypes.data_as(C.POINTER(C.c_float)))
        self.set(controls)
        act = C.CFUNCTYPE(None, C.c_void_p)(self.d.activate) if self.d.activate else None
        if act:
            act(self.h)

    def set(self, controls):
        for k, v in controls.items():
            if k not in self.ctl:
                raise KeyError(f"unknown control port: {k}")
            self.ctl[k][0] = float(v)

    def get(self, name):
        return float(self.ctl[name][0])

    def process(self, x):
        """x: (n, n_in) or (n,) float32 -> (n, n_out) or (n,)"""
        x = np.asarray(x, np.float32)
        mono_in = x.ndim == 1
        if mono_in:
            x = x[:, None]
        n = len(x)
        out = np.zeros((n, len(self.audio_out)), np.float32)
        for s in range(0, n, self.max_block):
            m = min(self.max_block, n - s)
            for c, b in enumerate(self.audio_in):
                b[:m] = x[s:s + m, c]
            self.d.run(self.h, m)
            for c, b in enumerate(self.audio_out):
                out[s:s + m, c] = b[:m]
        return out[:, 0] if out.shape[1] == 1 else out

    def close(self):
        if self.h:
            self.d.cleanup(self.h)
            self.h = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
