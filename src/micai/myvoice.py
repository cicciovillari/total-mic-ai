"""The "only my voice" service: opens the source only while the enrolled voice is speaking.

Logic: block-wise energy VAD; at the start of a sentence the first decision comes after
min_window_s of speech (growing windows up to max_window_s, one threshold per window length).
The signal is delayed by delay_ms so the opening does not cut the attack. If the enrolled
speaker talked less than continuity_s ago, a new sentence opens at once (and is checked later).
Similarities are averaged (score_smooth) with hysteresis: two overlapping voices do not flicker.
"""
import queue
import signal
import subprocess
import threading
import time

import numpy as np
from scipy.signal import butter, sosfilt

from . import dsp, pw, voice

MS = 1e-3


class Gate:
    def __init__(self, cfg, vp):
        m, fs = cfg["myvoice"], cfg["audio"]["rate"]
        self.m, self.fs = m, fs
        self.sr = cfg["speaker"]["model_rate"]
        self.vp = vp
        self.centroid = vp["centroid"]
        self.block = int(m["block_ms"] * MS * fs)
        self.delay = int(m["delay_ms"] * MS * fs)
        self.floor = 10 ** (m["floor_db"] / dsp.DB_AMPL)
        self.eps = cfg["speaker"]["dither"]
        bs = self.block / fs
        self.a_att = np.exp(-bs / (m["attack_ms"] * MS))
        self.a_rel = np.exp(-bs / (m["release_ms"] * MS))
        self.hang = int(m["vad_hang_ms"] * MS / bs)
        self.hold_blocks = int(m["hold_ms"] * MS / bs)
        self.dec_blocks = max(1, int(m["decision_ms"] * MS / bs))
        self.sos = butter(m["lowpass_order"], m["lowpass_hz"], fs=fs, output="sos")
        self.emb = voice.Embedder(cfg)
        self.jobs, self.results = queue.Queue(maxsize=1), queue.Queue()
        threading.Thread(target=self._worker, daemon=True).start()
        self.reset()

    def _worker(self):
        while True:
            w, L = self.jobs.get()
            e = self.emb(w)
            self.results.put((None if e is None else float(e @ self.centroid), L))

    def reset(self):
        self.zi = np.zeros((self.sos.shape[0], 2))
        self.ring = np.zeros(int(self.m["ring_s"] * self.sr), np.float32)
        self.phase = 0
        self.dline = np.zeros(self.delay + self.block, np.float32)
        self.gain = self.floor
        self.target = self.floor
        self.speech_blocks = 0     # speech in the current sentence
        self.silence = self.hang + 1
        self.score = None
        self.state = "silence"
        self.hold = 0
        self.last_me = -np.inf
        self.nblk = 0
        self.busy = False
        self.last_sim = None

    def _decide(self, sim, L):
        thr = voice.threshold(self.vp, L)
        a = self.m["score_smooth"]
        self.score = sim if self.score is None else a * self.score + (1 - a) * sim
        self.last_sim = sim
        if self.score >= thr:
            self.state, self.target, self.hold = "me", 1.0, self.hold_blocks
        elif self.score < thr - self.m["hysteresis"] and self.hold == 0:
            self.state, self.target = "other", self.floor

    def process(self, x):
        n = len(x)
        self.nblk += 1
        t = self.nblk * n / self.fs
        # resample to 16 kHz for the voiceprint (low-pass + decimation)
        y, self.zi = sosfilt(self.sos, x, zi=self.zi)
        step = self.fs // self.sr
        y16 = y[(step - self.phase) % step::step]
        self.phase = (self.phase + n) % step
        k = len(y16)
        self.ring = np.roll(self.ring, -k)
        self.ring[-k:] = y16
        # VAD
        voiced = dsp.db(np.mean(x ** 2), self.eps) > self.m["vad_db"]
        if voiced:
            if self.silence > self.hang:          # start of a sentence
                self.speech_blocks = 0
                self.score = None
                if t - self.last_me < self.m["continuity_s"]:
                    self.state, self.target, self.hold = "me", 1.0, self.hold_blocks
                else:
                    self.state = "checking"
            self.silence = 0
            self.speech_blocks += 1
        else:
            self.silence += 1
            if self.silence > self.hang and self.state != "silence":
                if self.state == "me":
                    self.last_me = t
                self.state, self.target = "silence", self.floor
        # results and new requests to the speaker model
        while not self.results.empty():
            sim, L = self.results.get()
            self.busy = False
            if sim is not None and self.state != "silence":
                self._decide(sim, L)
        L = self.speech_blocks * n / self.fs
        if (self.state != "silence" and not self.busy and L >= self.m["min_window_s"]
                and self.nblk % self.dec_blocks == 0):
            L = min(L, self.m["max_window_s"])
            self.busy = True
            self.jobs.put((self.ring[-int(L * self.sr):].copy(), L))
        if self.hold > 0:
            self.hold -= 1
        if self.state == "me":
            self.last_me = t
        # delay + ramped gain
        self.dline = np.concatenate([self.dline[n:], x])
        out = self.dline[:n].copy()
        a = self.a_att if self.target > self.gain else self.a_rel
        g_end = a * self.gain + (1 - a) * self.target
        out *= np.linspace(self.gain, g_end, n, dtype=np.float32)
        self.gain = g_end
        return out


def serve(cfg, verbose=False):
    vp = voice.load(cfg)
    if vp is None:
        raise SystemExit("no voiceprint: run 'mic-ai enroll'")
    m, fs = cfg["myvoice"], cfg["audio"]["rate"]
    node = cfg["sources"]["my_voice"]["node"]
    gate = Gate(cfg, vp)
    stop = False

    def _sig(*_):
        nonlocal stop
        stop = True
    signal.signal(signal.SIGTERM, _sig)
    signal.signal(signal.SIGINT, _sig)
    print(f"myvoice: source {m['source']}, thresholds {np.round(vp['thr_values'], 2).tolist()}, "
          f"delay {m['delay_ms']} ms", flush=True)
    lat = f"{m['block_ms']}ms"
    while not stop:
        if not pw.has_consumers(node):          # zero cost while nobody uses it
            time.sleep(m["poll_s"])
            continue
        print("in use: starting", flush=True)
        gate.reset()
        rec = pw.Recorder(m["source"], fs, 1, lat)
        play = subprocess.Popen(["pw-play", "-P", "{ node.autoconnect = false node.name = %s_play }" % node,
                                 "--rate", str(fs), "--channels", "1", "--format", "f32",
                                 "--latency", lat, "--raw", "-"],
                                stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
        for _ in range(m["link_retries"]):
            if pw.run(["pw-link", f"{node}_play:output_MONO", f"{node}_in:input_MONO"]).returncode == 0:
                break
            time.sleep(m["link_wait_s"])
        else:
            print("cannot link the output", flush=True)
        play.stdin.write(np.zeros(int(m["prefill_ms"] * MS * fs), np.float32).tobytes())
        last_check = last_log = time.time()
        try:
            while not stop:
                b = rec.read(gate.block)
                if b is None:
                    break
                play.stdin.write(gate.process(b[:, 0]).tobytes())
                now = time.time()
                if verbose and now - last_log > m["log_every_s"]:
                    print(f"state {gate.state} sim {gate.last_sim} gain {gate.gain:.2f}", flush=True)
                    last_log = now
                if now - last_check > m["check_s"]:
                    last_check = now
                    if not pw.has_consumers(node):
                        print("no longer in use: pausing", flush=True)
                        break
        except BrokenPipeError:
            pass
        finally:
            rec.close()
            play.kill()
            play.wait()
        if not stop:
            time.sleep(m["restart_wait_s"])
