"""mic-ai: smart microphone for the laptop microphone array (PipeWire).

Virtual PipeWire sources:
  voice     average of the microphones + DeepFilterNet (noise removal, all voices)
  front     directional filter (SRP-PHAT + MVDR) + DeepFilterNet: only who is in front
  my-voice  front + speaker check: only the enrolled voice

Commands:
  calibrate       guided calibration with a window (or --terminal for the terminal)
  enroll          voiceprint from an audio file (default: paths.enroll_audio in the config)
  setup           regenerate the PipeWire config and restart the chain
  mode MODE       default microphone: voice | front | my-voice | off
  set KEY VALUE   change a parameter (e.g. beam.width_deg 30) and apply it
  status          state of services, calibration, voiceprint and sources
  build           rebuild the directional filter plugin
  reanalyze DIR   repeat the tuning from saved calibration recordings
  myvoice         "only my voice" service (used by systemd)

Configuration: ~/.config/mic-ai/config.yaml
"""
import argparse

import yaml

from . import __version__, calib, chain, config, pw, voice

# CLI mode name -> key in cfg["sources"]
MODES = {"voice": "voice", "front": "front", "my-voice": "my_voice"}


def cmd_setup(cfg, a):
    calib.apply(cfg)


def cmd_build(cfg, a):
    b = cfg["build"]
    src = config.HERE.parent / "beam" / "mic_ai_beam.c"
    out = config.path(cfg, "ladspa_dir") / cfg["paths"]["beam_plugin"]
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".new")
    r = pw.run([b["compiler"], *b["flags"], "-o", str(tmp), str(src), *b["libs"]])
    if r.returncode:
        raise SystemExit(r.stderr)
    tmp.replace(out)   # atomic replace: a running chain keeps its old copy
    print(f"built {out}")


def cmd_calibrate(cfg, a):
    if not a.terminal:
        from . import gui
        return gui.main()
    recs, noise = {}, None
    c = cfg["calibration"]
    for i, st in enumerate(calib.steps(cfg)):
        while True:
            print(f"\n[{i + 1}/{len(calib.steps(cfg))}] {st['title']}\n  {st['text']}")
            input("  Press Enter when you are in position...")
            secs = c["silence_seconds"] if st["expect"] == "noise" else c["seconds"]
            rec = pw.Recorder(cfg["audio"]["mic_node"], cfg["audio"]["rate"], cfg["audio"]["channels"],
                              cfg["audio"]["record_latency"])
            rec.read(int(c["countdown_s"] * cfg["audio"]["rate"]))
            print("  recording..." if st["expect"] == "noise" else "  SPEAK NOW", flush=True)
            x = rec.read(int(secs * cfg["audio"]["rate"]))
            rec.close()
            ok, why, _ = calib.quality(cfg, x, st, noise)
            print("  " + why)
            if ok:
                recs[st["id"]] = x
                if st["expect"] == "noise":
                    noise = calib.noise_db(cfg, x)
                break
    print(f"\nrecordings saved in {calib.save_recordings(cfg, recs)}")
    finish(cfg, recs, noise)


def finish(cfg, recs, noise):
    geo = calib.estimate_geometry(cfg, recs, noise)
    print(f"microphones along the screen (cm): {geo['positions_cm']}  residual {geo['residual_us']} us")
    beam, before, after = calib.tune(cfg, recs, geo, noise,
                                     lambda f, m: print(f"\r  tuning {f * 100:3.0f}% {m:40s}", end="", flush=True))
    print("\n\ndB relative to the unfiltered microphones\nposition                   before       after")
    for st in calib.steps(cfg):
        if st["id"] in after:
            print(f"  {st['title']:20s} {before[st['id']]:+8.1f} dB  {after[st['id']]:+8.1f} dB")
    cfg["beam"] = beam
    if cfg["calibration"]["enroll_front_speech"]:
        calib.enroll(cfg, calib.front_clips(cfg, recs))
    calib.apply(cfg)


def cmd_reanalyze(cfg, a):
    recs = calib.load_recordings(a.dir)
    sil = [s["id"] for s in calib.steps(cfg) if s["expect"] == "noise" and s["id"] in recs]
    finish(cfg, recs, calib.noise_db(cfg, recs[sil[0]]) if sil else None)


def cmd_enroll(cfg, a):
    if a.file:
        cfg["paths"]["enroll_audio"] = a.file
    calib.enroll(cfg)
    config.save(cfg)
    pw.run(["systemctl", "--user", "enable", cfg["services"]["myvoice"]])
    pw.restart(cfg["services"]["myvoice"])


def cmd_mode(cfg, a):
    name = cfg["audio"]["mic_node"] if a.mode == "off" else cfg["sources"][MODES[a.mode]]["node"]
    if a.mode == "my-voice" and voice.load(cfg) is None:
        raise SystemExit("a voiceprint is needed first: mic-ai enroll")
    nid = pw.node_id(name)
    if nid is None:
        raise SystemExit(f"node {name} not found (is mic-ai-chain running?)")
    r = pw.run(["wpctl", "set-default", str(nid)])
    if r.returncode:
        raise SystemExit(r.stderr)
    print(f"default microphone: {a.mode} ({name})")


def cmd_status(cfg, a):
    for k in ("chain", "myvoice"):
        u = cfg["services"][k]
        print(f"{u:24s} {'active' if pw.unit_active(u) else 'NOT active'}")
    b = cfg["beam"]
    print("calibration              " + (f"yes: beam {b['width_deg']:.0f}° + {b['slope_deg']:.0f}°, "
                                         f"floor {b['floor_db']:.0f} dB, MVDR {'on' if b['mvdr'] else 'off'}"
                                         if chain.is_calibrated(cfg) else "NO (mic-ai calibrate)"))
    vp = voice.load(cfg)
    print("voiceprint               " + (f"yes, thresholds {[round(float(t), 2) for t in vp['thr_values']]}"
                                         if vp is not None else "NO (mic-ai enroll)"))
    dfn = cfg["dfn"]["controls"]
    print(f"noise removal            DeepFilterNet, limit {dfn['Attenuation Limit (dB)']:.0f} dB")
    names = pw.node_names()
    for m, k in MODES.items():
        n = cfg["sources"][k]["node"]
        print(f"  {m:9s} {n:18s} {'present' if n in names else 'MISSING'}")
    print(f"default                  {pw.default_source()}")


def cmd_set(cfg, a):
    d = cfg
    keys = a.key.split(".")
    for k in keys[:-1]:
        d = d[k]
    if keys[-1] not in d:
        raise SystemExit(f"unknown key: {a.key}")
    d[keys[-1]] = yaml.safe_load(a.value)
    print(f"{a.key} = {d[keys[-1]]!r}")
    calib.apply(cfg)


def cmd_myvoice(cfg, a):
    from . import myvoice
    myvoice.serve(cfg, a.verbose)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mic-ai", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--version", action="version", version=f"mic-ai {__version__}")
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("calibrate", help="guided calibration")
    p.add_argument("--terminal", action="store_true", help="no window, run in the terminal")
    p.set_defaults(fn=cmd_calibrate)
    p = sp.add_parser("reanalyze", help="repeat the tuning from saved recordings")
    p.add_argument("dir", help="folder with the .npy recordings of a calibration")
    p.set_defaults(fn=cmd_reanalyze)
    p = sp.add_parser("enroll", help="voiceprint from an audio file")
    p.add_argument("--file", default=None, help="audio file with your voice (any format ffmpeg reads)")
    p.set_defaults(fn=cmd_enroll)
    sp.add_parser("setup", help="regenerate mic-ai.conf and restart the chain").set_defaults(fn=cmd_setup)
    p = sp.add_parser("mode", help="set the default microphone")
    p.add_argument("mode", choices=list(MODES) + ["off"])
    p.set_defaults(fn=cmd_mode)
    sp.add_parser("status", help="show the state of mic-ai").set_defaults(fn=cmd_status)
    p = sp.add_parser("set", help="change a parameter, e.g. beam.width_deg 30")
    p.add_argument("key")
    p.add_argument("value")
    p.set_defaults(fn=cmd_set)
    sp.add_parser("build", help="rebuild the beam plugin").set_defaults(fn=cmd_build)
    p = sp.add_parser("myvoice", help="'only my voice' service (systemd)")
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(fn=cmd_myvoice)
    a = ap.parse_args(argv)
    a.fn(config.load(), a)
