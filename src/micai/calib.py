"""Calibration: quality check of the recordings, delay estimation, beam tuning."""
import itertools
import time

import numpy as np

from . import chain, config, dsp, pw, voice

US = 1e6   # seconds -> microseconds
M_TO_CM = 100.0


def steps(cfg):
    return cfg["calibration"]["steps"]


def eps(cfg):
    return float(cfg["beam"]["epsilon"])


def frame_db(cfg, x):
    """Level per frame (dBFS) of the channel average."""
    n = int(cfg["calibration"]["vad_frame_s"] * cfg["audio"]["rate"])
    m = x.mean(axis=1) if x.ndim > 1 else x
    return dsp.db(dsp.frame_power(m, n), eps(cfg))


def noise_db(cfg, silence):
    return float(np.median(frame_db(cfg, silence)))


def quality(cfg, x, step, noise):
    """Check a recording. Returns (ok, message, measures).
    Valid speech = frames above the noise floor measured in the silence step, with energy
    concentrated in the voice band, for a minimum total duration."""
    c = cfg["calibration"]
    fs = cfg["audio"]["rate"]
    fdb = frame_db(cfg, x)
    clip = float(np.mean(np.abs(x) >= c["clip_level"]))
    m = {"level_db": float(np.percentile(fdb, c["speech_percentile"])), "clip": clip}
    if step["expect"] == "noise":
        lo, hi = np.percentile(fdb, c["silence_spread_percentiles"])
        if hi - lo > c["silence_max_spread_db"]:
            return False, "There was noise or someone was talking: repeat and stay quiet.", m
        return True, f"background noise {np.median(fdb):.0f} dBFS", m
    if noise is None:
        return False, "The silence measurement is missing: start again from the first step.", m
    n = int(c["vad_frame_s"] * fs)
    mono = x.mean(axis=1)
    band = dsp.bandpass(mono, c["voice_band_hz"], fs, c["bandpass_order"])
    pb = dsp.frame_power(band, n)
    pt = dsp.frame_power(mono, n)
    k = min(len(pb), len(fdb))
    loud = fdb[:k] > noise + c["min_speech_db_over_noise"]
    voicy = pb[:k] >= c["min_voice_band_ratio"] * (pt[:k] + eps(cfg))
    speech = loud & voicy
    secs = float(np.sum(speech) * c["vad_frame_s"])
    frac = float(np.mean(speech))
    m.update(speech_fraction=frac, speech_s=secs)
    if clip > c["max_clip_fraction"]:
        return False, "Too loud (clipping): speak a bit more softly or move away.", m
    if secs < c["min_speech_s"] or frac < c["min_speech_fraction"]:
        return False, (f"I cannot hear you well enough ({secs:.1f} s of speech): repeat, speaking "
                       "continuously and a bit louder."), m
    return True, f"ok: {secs:.1f} s of speech", m


def speech_frames(cfg, x, noise):
    """Start indices of the GCC blocks that contain speech."""
    c = cfg["calibration"]
    n = c["gcc_nfft"]
    hop = n // 2
    starts = np.arange(0, len(x) - n, hop)
    if not len(starts):
        return starts
    e = np.array([np.mean(x[s:s + n] ** 2) for s in starts])
    thr = max(np.percentile(e, c["speech_percentile"]),
              10 ** ((noise + c["min_speech_db_over_noise"]) / dsp.DB_POWER) if noise is not None else 0)
    return starts[e >= thr]


def estimate_geometry(cfg, recs, noise):
    """Per-microphone delays: tau_i = front_i + axis_i * sin(angle), by least squares over all
    pairs and all positions with a known angle. recs: {id: (n, channels)}."""
    c, fs = cfg["calibration"], cfg["audio"]["rate"]
    nch = cfg["audio"]["channels"]
    rows, obs, wts, per_step = [], [], [], {}
    for st in steps(cfg):
        x = recs.get(st["id"])
        if x is None or st["angle"] is None:
            continue
        y = dsp.bandpass(x, c["gcc_band_hz"], fs, c["bandpass_order"])
        fr = speech_frames(cfg, y, noise)
        if not len(fr):
            continue
        d = dsp.gcc_phat(y, fs, fr, c["gcc_nfft"], c["gcc_upsample"], c["gcc_max_lag_s"], eps(cfg))
        per_step[st["id"]] = {f"{i + 1}-{j + 1}": round(float(t) * US, 1) for (i, j), (t, q) in d.items()}
        s = np.sin(np.radians(st["angle"]))
        for (i, j), (t, q) in d.items():
            r = np.zeros(2 * (nch - 1))   # unknowns: front_2..n, axis_2..n (mic 1 = reference)
            for k, sign in ((j, 1.0), (i, -1.0)):
                if k > 0:
                    r[k - 1] += sign
                    r[nch - 1 + k - 1] += sign * s
            rows.append(r)
            obs.append(t * US)
            wts.append(q)
    if not rows:
        raise RuntimeError("no usable recording")
    A, b, w = np.array(rows), np.array(obs), np.sqrt(np.array(wts))
    sol, *_ = np.linalg.lstsq(A * w[:, None], b * w, rcond=None)
    resid = float(np.sqrt(np.average((A @ sol - b) ** 2, weights=w ** 2)))
    front = [0.0] + [float(v) for v in sol[:nch - 1]]
    axis = [0.0] + [float(v) for v in sol[nch - 1:]]
    # reference at the centre of the array: symmetric delays
    front = [f - float(np.mean(front)) for f in front]
    axis = [a - float(np.mean(axis)) for a in axis]
    pos_cm = [a / US * cfg["physics"]["speed_of_sound_mps"] * M_TO_CM for a in axis]
    return {"front_us": [round(v, 2) for v in front], "axis_us": [round(v, 2) for v in axis],
            "positions_cm": [round(float(v), 1) for v in pos_cm], "residual_us": round(resid, 1),
            "pairs_us": per_step}


def _energy(cfg, y, frames_mask):
    n = int(cfg["calibration"]["vad_frame_s"] * cfg["audio"]["rate"])
    p = dsp.frame_power(y, n)
    k = min(len(p), len(frames_mask))
    return float(np.sum(p[:k][frames_mask[:k]]))


def attenuation(cfg, beam, recs, noise, ref=None):
    """Beam attenuation in dB relative to the microphone average, for each position (on speech)."""
    out, ref = {}, ref if ref is not None else {}
    byp = dict(beam, bypass=True)
    for st in steps(cfg):
        x = recs.get(st["id"])
        if x is None or st["expect"] == "noise":
            continue
        if st["id"] not in ref:
            p = chain.beam_plugin(cfg, byp)
            r = p.process(x)
            p.close()
            fdb = dsp.db(dsp.frame_power(r, int(cfg["calibration"]["vad_frame_s"] * cfg["audio"]["rate"])),
                         eps(cfg))
            thr = max(np.percentile(fdb, cfg["calibration"]["speech_percentile"]),
                      (noise if noise is not None else -np.inf) + cfg["calibration"]["min_speech_db_over_noise"])
            mask = fdb >= thr
            ref[st["id"]] = (mask, _energy(cfg, r, mask))
        mask, er = ref[st["id"]]
        p = chain.beam_plugin(cfg, beam)
        y = p.process(x)
        p.close()
        out[st["id"]] = round(float(dsp.DB_POWER * np.log10((_energy(cfg, y, mask) + eps(cfg)) / (er + eps(cfg)))), 1)
    return out, ref


def score(cfg, att):
    t = cfg["calibration"]["tuning"]
    loss, num, den = 0.0, 0.0, 0.0
    for st in steps(cfg):
        a = att.get(st["id"])
        if a is None:
            continue
        if st["expect"] == "pass":
            loss = max(loss, -a)
        elif st["expect"] in ("reject", "reject_partial"):
            w = t["weight_reject"] if st["expect"] == "reject" else t["weight_reject_partial"]
            num += w * a
            den += w
    return (num / den if den else 0.0) + t["penalty_per_db"] * max(0.0, loss - t["max_front_loss_db"])


def tune(cfg, recs, geometry, noise, progress=lambda f, msg: None):
    """Search the best width, slope and floor. Returns (beam, att_before, att_after)."""
    t = cfg["calibration"]["tuning"]
    beam = dict(cfg["beam"], front_us=geometry["front_us"], axis_us=geometry["axis_us"], bypass=False)
    before, ref = attenuation(cfg, beam, recs, noise)
    cands = list(itertools.product(t["widths_deg"], t["slopes_deg"]))
    total = len(cands) + len(t["floors_db"])
    best, best_s, done = None, None, 0
    for w, s in cands:
        b = dict(beam, width_deg=float(w), slope_deg=float(s))
        att, _ = attenuation(cfg, b, recs, noise, ref)
        sc = score(cfg, att)
        if best_s is None or sc < best_s:
            best, best_s = b, sc
        done += 1
        progress(done / total, f"width {w}°, slope {s}°")
    for f in t["floors_db"]:
        b = dict(best, floor_db=float(f))
        att, _ = attenuation(cfg, b, recs, noise, ref)
        sc = score(cfg, att)
        if sc < best_s:
            best, best_s = b, sc
        done += 1
        progress(done / total, f"floor {f} dB")
    after, _ = attenuation(cfg, best, recs, noise, ref)
    return best, before, after


def save_recordings(cfg, recs):
    d = config.path(cfg, "calibration_dir") / time.strftime("%Y%m%d-%H%M%S")
    d.mkdir(parents=True, exist_ok=True)
    for k, x in recs.items():
        np.save(d / f"{k}.npy", x.astype(np.float32))
    return d


def load_recordings(d):
    return {f.stem: np.load(f) for f in sorted(config.Path(d).glob("*.npy"))}


def enroll_views(cfg, x48):
    """Views of a mono clip for the voiceprint: raw and after DeepFilterNet (as in real use)."""
    views = [x48]
    if cfg["speaker"]["enroll"]["also_through_dfn"]:
        p = chain.dfn_plugin(cfg)
        views.append(p.process(x48))
        p.close()
    return views


def enroll(cfg, extra_clips48=(), log=print):
    """Voiceprint from the reference file plus optional clips (e.g. the front steps of the calibration)."""
    recs = []
    f = config.path(cfg, "enroll_audio")
    if f.exists():
        log(f"voiceprint: using {f}")
        recs.append(enroll_views(cfg, dsp.read_audio(f, cfg["audio"]["rate"])))
    for c in extra_clips48:
        recs.append(enroll_views(cfg, c))
    if not recs:
        raise SystemExit(f"no audio for the voiceprint ({f} not found)")
    data, rep = voice.build(cfg, recs, log=log)
    p = voice.save(cfg, data)
    log(f"voiceprint saved in {p} ({rep['segments']} segments)")
    return rep


def front_clips(cfg, recs):
    """Mono clips of the front steps processed by the beam (to enrich the voiceprint)."""
    out = []
    for st in steps(cfg):
        if st["expect"] == "pass" and st["id"] in recs:
            p = chain.beam_plugin(cfg)
            out.append(p.process(recs[st["id"]]))
            p.close()
    return out


def apply(cfg, log=print):
    """Save the config, regenerate mic-ai.conf, restart only the mic-ai services."""
    config.save(cfg)
    conf = config.path(cfg, "pipewire_conf")
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(chain.render(cfg))
    r = pw.restart(cfg["services"]["chain"])
    log("chain restarted" if r.returncode == 0 else f"restart error: {r.stderr.strip()}")
    if voice.load(cfg) is not None:
        pw.run(["systemctl", "--user", "enable", cfg["services"]["myvoice"]])
        pw.restart(cfg["services"]["myvoice"])
        log("'only my voice' service restarted")
