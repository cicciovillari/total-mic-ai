"""Voiceprint with WeSpeaker CAM++: fbank, embedding, enrollment from a file or from recordings."""
import numpy as np

from . import config, dsp

_mel = {}


def fbank(x16, fb):
    """Kaldi-style fbank (as in WeSpeaker) with CMN. x16 float in [-1, 1] at 16 kHz."""
    x = x16.astype(np.float64) * fb["pcm_scale"]
    fl, fsh, nfft, nmel = fb["frame_len"], fb["frame_shift"], fb["nfft"], fb["n_mels"]
    sr = fb["rate"]
    if len(x) < fl:
        return None
    nfr = 1 + (len(x) - fl) // fsh
    idx = np.arange(fl)[None, :] + fsh * np.arange(nfr)[:, None]
    fr = x[idx]
    fr = fr - fr.mean(axis=1, keepdims=True)
    a = fb["preemph"]
    fr = np.concatenate([fr[:, :1] * (1 - a), fr[:, 1:] - a * fr[:, :-1]], axis=1)
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(fl) / (fl - 1))) ** fb["window_pow"]
    spec = np.abs(np.fft.rfft(fr * win, nfft)) ** 2
    key = (nfft, nmel, sr)
    if key not in _mel:
        def mel(f):
            return 1127.0 * np.log(1 + f / 700.0)   # Kaldi mel scale
        pts = np.linspace(mel(fb["low_hz"]), mel(sr / 2), nmel + 2)
        bm = mel(np.arange(nfft // 2 + 1) * sr / nfft)
        m = np.zeros((nmel, nfft // 2 + 1))
        for i in range(nmel):
            lo, c, hi = pts[i], pts[i + 1], pts[i + 2]
            m[i] = np.maximum(0, np.minimum((bm - lo) / (c - lo), (hi - bm) / (hi - c)))
        _mel[key] = m.T
    feat = np.log(np.maximum(spec @ _mel[key], np.finfo(np.float32).eps))
    feat -= feat.mean(axis=0, keepdims=True)
    return feat.astype(np.float32)


class Embedder:
    def __init__(self, cfg):
        import onnxruntime as ort
        sp = cfg["speaker"]
        self.fb = dict(sp["fbank"], rate=sp["model_rate"])
        self.input = sp["model_input"]
        self.eps = sp["dither"]
        so = ort.SessionOptions()
        so.intra_op_num_threads = sp["threads"]
        so.inter_op_num_threads = 1
        self.s = ort.InferenceSession(str(config.path(cfg, "speaker_model")), so,
                                      providers=["CPUExecutionProvider"])
        self.s.run(None, {self.input: np.zeros((1, sp["warmup_frames"], self.fb["n_mels"]), np.float32)})

    def __call__(self, x16):
        f = fbank(x16, self.fb)
        if f is None or len(f) < self.fb["min_frames"]:
            return None
        e = self.s.run(None, {self.input: f[None]})[0][0]
        return e / (np.linalg.norm(e) + self.eps)


def voiced_segments(x16, sr, seg_s, hop_s, en):
    """Windows of seg_s seconds with enough speech (energy VAD relative to the peak)."""
    n, h, fr = int(seg_s * sr), int(hop_s * sr), int(en["vad_frame_s"] * sr)
    p = dsp.frame_power(x16, fr)
    eps = np.finfo(np.float32).tiny
    thr = dsp.db(p.max(), eps) + en["vad_db"]
    v = dsp.db(p, eps) > thr
    out = []
    for i in range(0, len(x16) - n + 1, h):
        a, b = i // fr, (i + n) // fr
        if np.mean(v[a:b]) >= en["min_voiced_fraction"]:
            out.append(x16[i:i + n])
    return out


def embed_all(emb, x16, sr, seg_s, hop_s, en):
    E = [emb(s) for s in voiced_segments(x16, sr, seg_s, hop_s, en)]
    return np.array([e for e in E if e is not None])


def impostor_embeddings(cfg, emb, seg_s):
    """Embeddings of other voices (audio files in impostor_dir), used to set the threshold."""
    sp, en = cfg["speaker"], cfg["speaker"]["enroll"]
    d = config.Path(en["impostor_dir"]).expanduser()
    out = []
    for f in sorted(d.glob("*")) if d.exists() else []:
        try:
            x = dsp.read_audio(f, sp["model_rate"])
        except Exception:
            continue
        E = embed_all(emb, x, sp["model_rate"], seg_s, seg_s, en)
        if len(E):
            out.append(E)
    return np.concatenate(out) if out else np.zeros((0, 1))


def build(cfg, recordings, log=print):
    """Voiceprint from a list of recordings; each one is a list of mono 48 kHz "views" of the
    same audio (e.g. raw and after DeepFilterNet). Returns (data to save, report)."""
    sp, en = cfg["speaker"], cfg["speaker"]["enroll"]
    sr, fs = sp["model_rate"], cfg["audio"]["rate"]
    emb = Embedder(cfg)
    recs = [[dsp.resample(v, fs, sr) for v in views] for views in recordings]

    def embs(views, a=None, b=None, seg=None, hop=None):
        out = []
        for v in views:
            part = v if a is None else np.concatenate([v[:a], v[b:]]) if seg is None else v[a:b]
            E = embed_all(emb, part, sr, seg or en["segment_s"], hop or en["hop_s"], en)
            if len(E):
                out.append(E)
        return np.concatenate(out) if out else np.zeros((0, 0))

    E = np.concatenate([e for e in (embs(r) for r in recs) if len(e)])
    if len(E) < en["min_segments"]:
        raise SystemExit(f"too little speech ({len(E)} segments, {en['min_segments']} needed)")
    centroid = E.mean(axis=0)
    centroid /= np.linalg.norm(centroid)
    # drop segments that are not the voice (knocks, noises, laughs): far from the centroid
    keep = E @ centroid >= en["outlier_sim"]
    E = E[keep]
    centroid = E.mean(axis=0)
    centroid /= np.linalg.norm(centroid)
    report = {"segments": int(len(E)), "windows": {}}
    thr = {}
    for w in en["test_windows_s"]:
        own = []
        # cross-validation: half of a recording against the centroid of the rest
        for k, r in enumerate(recs):
            half = len(r[0]) // 2
            for a, b in ((0, half), (half, len(r[0]))):
                test = embs(r, a, b, seg=w, hop=w)
                test = test[test @ centroid >= en["outlier_sim"]] if len(test) else test
                rest = [embs(rr) for j, rr in enumerate(recs) if j != k] + [embs(r, a, b)]
                rest = [x for x in rest if len(x)]
                if len(test) and rest:
                    cc = np.concatenate(rest).mean(axis=0)
                    own.extend(test @ (cc / np.linalg.norm(cc)))
        own = np.array(own)
        imp = impostor_embeddings(cfg, emb, w)
        oth = imp @ centroid if imp.shape[1] == len(centroid) else np.zeros(0)
        lo = np.percentile(own, en["own_percentile"]) if len(own) else en["threshold_max"]
        hi = oth.max() if len(oth) else en["threshold_min"]
        t = float(np.clip(hi + en["margin"] * (lo - hi), en["threshold_min"], en["threshold_max"]))
        thr[w] = t
        rep = {"own_mean": float(own.mean()) if len(own) else None, "own_p": float(lo),
               "others_mean": float(oth.mean()) if len(oth) else None,
               "others_max": float(hi) if len(oth) else None, "threshold": t,
               "own_reject": float(np.mean(own < t)) if len(own) else None,
               "others_accept": float(np.mean(oth >= t)) if len(oth) else None}
        report["windows"][w] = rep
        log(f"  window {w:.1f} s: own voice mean {rep['own_mean']:.2f} (p{en['own_percentile']} {lo:.2f})"
            + (f", other voices mean {rep['others_mean']:.2f} max {hi:.2f}" if len(oth) else "")
            + f" -> threshold {t:.2f}")
    data = {"centroid": centroid.astype(np.float32), "embs": E.astype(np.float32),
            "thr_windows": np.array(list(thr.keys()), np.float32),
            "thr_values": np.array(list(thr.values()), np.float32)}
    return data, report


def save(cfg, data):
    p = config.path(cfg, "voiceprint")
    p.parent.mkdir(parents=True, exist_ok=True)
    np.savez(p, **data)
    return p


def load(cfg):
    p = config.path(cfg, "voiceprint")
    return dict(np.load(p)) if p.exists() else None


def threshold(vp, window_s):
    return float(np.interp(window_s, vp["thr_windows"], vp["thr_values"]))
