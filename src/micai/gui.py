"""Guided calibration (GTK4 + libadwaita): records the positions, tunes the beam, live test, apply."""
import math
import threading

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

import numpy as np  # noqa: E402

from . import calib, chain, config, dsp, pw  # noqa: E402

APP_ID = "io.github.cicciovillari.MicAi"
MS = 1e-3


def label(text, css=None, wrap=True, xalign=0.5):
    w = Gtk.Label(label=text, wrap=wrap, xalign=xalign, justify=Gtk.Justification.CENTER)
    if css:
        for c in css.split():
            w.add_css_class(c)
    return w


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Microphone calibration")
        self.cfg = config.load()
        c = self.cfg["calibration"]
        self.steps = calib.steps(self.cfg)
        self.rate, self.nch = self.cfg["audio"]["rate"], self.cfg["audio"]["channels"]
        self.recs, self.noise, self.idx = {}, None, 0
        self.rec_thread = None
        self.cancel = threading.Event()
        self.result = None
        self.live = None
        self.set_default_size(*c["window_size"])

        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT)
        tv.set_content(self.stack)
        self.set_content(tv)
        self.connect("close-request", self._on_close)
        self._page_welcome()
        self._page_step()
        self._page_analysis()
        self._page_results()
        self._page_live()
        self._page_done()

    # ------------------------------------------------------------------ pages
    def _box(self):
        b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.cfg["calibration"]["ui_spacing"])
        m = self.cfg["calibration"]["ui_margin"]
        for side in ("top", "bottom", "start", "end"):
            getattr(b, f"set_margin_{side}")(m)
        return b

    def _button(self, text, cb, css="suggested-action pill"):
        bt = Gtk.Button(label=text, halign=Gtk.Align.CENTER)
        for cl in css.split():
            bt.add_css_class(cl)
        bt.connect("clicked", cb)
        return bt

    def _page_welcome(self):
        b = self._box()
        b.append(label("Microphone calibration", "title-1"))
        b.append(label(
            f"I will guide you through {len(self.steps)} steps. In each one I tell you where to stand: "
            "when you are in position press «I am in position» and, after the countdown, speak with a "
            "normal, continuous voice (read something or tell me about your day) until the bar is full.\n\n"
            "At the end I tune the directional filter by myself, you can test it live and with one "
            "click everything is saved and applied.", "body"))
        b.append(self._button("Start", lambda *_: self._show_step(0)))
        self.stack.add_named(b, "welcome")

    def _page_step(self):
        b = self._box()
        self.st_count = label("", "dim-label")
        self.st_title = label("", "title-1")
        self.st_text = label("", "title-4")
        self.st_big = label("", "title-1")
        self.st_msg = label("", "body")
        self.st_prog = Gtk.ProgressBar(show_text=False)
        self.st_levels = []
        lv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=self.cfg["calibration"]["ui_spacing_small"])
        for i in range(self.nch):
            row = Gtk.Box(spacing=self.cfg["calibration"]["ui_spacing_small"])
            row.append(label(f"mic {i + 1}", "caption", wrap=False))
            bar = Gtk.LevelBar(min_value=0, max_value=1, hexpand=True)
            row.append(bar)
            lv.append(row)
            self.st_levels.append(bar)
        btns = Gtk.Box(spacing=self.cfg["calibration"]["ui_spacing"], halign=Gtk.Align.CENTER)
        self.bt_rec = self._button("I am in position", self._on_record)
        self.bt_next = self._button("Next", self._on_next)
        self.bt_back = self._button("Back", self._on_back, "pill")
        for w in (self.bt_back, self.bt_rec, self.bt_next):
            btns.append(w)
        for w in (self.st_count, self.st_title, self.st_text, self.st_big, self.st_prog, lv, self.st_msg, btns):
            b.append(w)
        self.stack.add_named(b, "step")

    def _page_analysis(self):
        b = self._box()
        b.append(label("Analysing the recordings", "title-1"))
        self.an_spin = Gtk.Spinner(spinning=True)
        b.append(self.an_spin)
        self.an_prog = Gtk.ProgressBar(show_text=True)
        b.append(self.an_prog)
        self.an_msg = label("", "body")
        b.append(self.an_msg)
        self.stack.add_named(b, "analysis")

    def _page_results(self):
        b = self._box()
        b.append(label("Tuning result", "title-1"))
        self.res_geo = label("", "body")
        b.append(self.res_geo)
        self.res_grid = Gtk.Grid(column_spacing=self.cfg["calibration"]["ui_spacing"],
                                 row_spacing=self.cfg["calibration"]["ui_spacing_small"],
                                 halign=Gtk.Align.CENTER)
        b.append(label("dB of voice relative to the unfiltered microphones (0 = passes untouched)", "caption"))
        b.append(self.res_grid)
        self.res_par = label("", "body")
        b.append(self.res_par)
        b.append(self._button("Live test", self._on_live))
        self.stack.add_named(b, "results")

    def _page_live(self):
        c = self.cfg["calibration"]
        b = self._box()
        b.append(label("Live test", "title-1"))
        b.append(label("Speak from different positions: the needle shows where the voice comes from, the "
                       "green zone is what passes. Adjust the width if needed, then save.", "body"))
        self.da = Gtk.DrawingArea(content_height=c["dial_height"], hexpand=True)
        self.da.set_draw_func(self._draw_dial)
        b.append(self.da)
        self.lv_state = label("", "title-2")
        b.append(self.lv_state)
        grid = Gtk.Grid(column_spacing=c["ui_spacing"], row_spacing=c["ui_spacing_small"])
        self.lv_in = Gtk.LevelBar(min_value=0, max_value=1, hexpand=True)
        self.lv_out = Gtk.LevelBar(min_value=0, max_value=1, hexpand=True)
        grid.attach(label("input", "caption", xalign=0), 0, 0, 1, 1)
        grid.attach(self.lv_in, 1, 0, 1, 1)
        grid.attach(label("output", "caption", xalign=0), 0, 1, 1, 1)
        grid.attach(self.lv_out, 1, 1, 1, 1)
        b.append(grid)
        self.sc_width = self._scale(b, "Beam width (degrees)", c["width_range_deg"], "width_deg")
        self.sc_floor = self._scale(b, "Attenuation outside the beam (dB)", c["floor_range_db"], "floor_db")
        b.append(self._button("Save and apply", self._on_save))
        self.stack.add_named(b, "live")

    def _scale(self, box, text, rng, key):
        box.append(label(text, "caption"))
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, rng[0], rng[1], rng[2])
        sc.set_draw_value(True)
        sc.connect("value-changed", lambda s: self._on_scale(key, s.get_value()))
        box.append(sc)
        return sc

    def _page_done(self):
        b = self._box()
        b.append(label("Done", "title-1"))
        self.done_msg = label("", "body")
        b.append(self.done_msg)
        self.done_spin = Gtk.Spinner()
        b.append(self.done_spin)
        self.bt_close = self._button("Close", lambda *_: self.close())
        b.append(self.bt_close)
        self.stack.add_named(b, "done")

    # ------------------------------------------------------------------ recording steps
    def _show_step(self, i):
        self.idx = i
        st = self.steps[i]
        self.st_count.set_label(f"Step {i + 1} of {len(self.steps)}")
        self.st_title.set_label(st["title"])
        self.st_text.set_label(st["text"])
        done = st["id"] in self.recs
        self.st_big.set_label("recorded ✓" if done else "")
        self.st_msg.set_label("")
        self.st_prog.set_fraction(1.0 if done else 0.0)
        self.bt_rec.set_label("Repeat" if done else "I am in position")
        self.bt_rec.set_sensitive(True)
        self.bt_next.set_sensitive(done)
        self.bt_back.set_sensitive(i > 0)
        self.stack.set_visible_child_name("step")

    def _on_back(self, *_):
        if self.idx > 0:
            self._show_step(self.idx - 1)

    def _on_next(self, *_):
        if self.idx + 1 < len(self.steps):
            self._show_step(self.idx + 1)
        else:
            self._start_analysis()

    def _on_record(self, *_):
        for w in (self.bt_rec, self.bt_next, self.bt_back):
            w.set_sensitive(False)
        st = self.steps[self.idx]
        c = self.cfg["calibration"]
        secs = c["silence_seconds"] if st["expect"] == "noise" else c["seconds"]
        self.rec_thread = threading.Thread(target=self._record, args=(st, secs), daemon=True)
        self.rec_thread.start()

    def _record(self, st, secs):
        c = self.cfg["calibration"]
        blk = int(c["level_refresh_ms"] * MS * self.rate)
        rec = pw.Recorder(self.cfg["audio"]["mic_node"], self.rate, self.nch, self.cfg["audio"]["record_latency"])
        try:
            # countdown (the audio is discarded meanwhile)
            cd = c["countdown_s"]
            n_cd = int(cd * self.rate / blk)
            for k in range(n_cd):
                x = rec.read(blk)
                if x is None or self.cancel.is_set():
                    return
                left = math.ceil(cd - k * blk / self.rate)
                GLib.idle_add(self._ui_record, f"{left}", None, x)
            msg = "Silence..." if st["expect"] == "noise" else "Speak now!"
            total = int(secs * self.rate / blk)
            chunks = []
            for k in range(total):
                x = rec.read(blk)
                if x is None or self.cancel.is_set():
                    return
                chunks.append(x)
                GLib.idle_add(self._ui_record, msg, (k + 1) / total, x)
        finally:
            rec.close()
        x = np.concatenate(chunks)
        ok, why, _ = calib.quality(self.cfg, x, st, self.noise)
        GLib.idle_add(self._ui_recorded, st, x, ok, why)

    def _meter(self, x):
        c = self.cfg["calibration"]
        lv = dsp.db(np.max(x ** 2, axis=0), calib.eps(self.cfg))
        return np.clip(1 - lv / c["meter_floor_db"], 0, 1)

    def _ui_record(self, big, frac, x):
        self.st_big.set_label(big)
        if frac is not None:
            self.st_prog.set_fraction(frac)
        for bar, v in zip(self.st_levels, self._meter(x)):
            bar.set_value(float(v))
        return False

    def _ui_recorded(self, st, x, ok, why):
        self.bt_rec.set_sensitive(True)
        self.bt_back.set_sensitive(self.idx > 0)
        if ok:
            self.recs[st["id"]] = x
            if st["expect"] == "noise":
                self.noise = calib.noise_db(self.cfg, x)
            self.st_big.set_label("recorded ✓")
            self.st_msg.set_label(why)
            self.bt_rec.set_label("Repeat")
            self.bt_next.set_sensitive(True)
        else:
            self.st_big.set_label("I cannot hear you, repeat")
            self.st_msg.set_label(why)
            self.st_prog.set_fraction(0)
            self.bt_rec.set_label("Try again")
        return False

    # ------------------------------------------------------------------ analysis
    def _start_analysis(self):
        self.stack.set_visible_child_name("analysis")
        threading.Thread(target=self._analyze, daemon=True).start()

    def _analyze(self):
        def prog(f, msg):
            GLib.idle_add(self._ui_prog, f, msg)
        try:
            calib.save_recordings(self.cfg, self.recs)
            prog(0.0, "estimating the delays between the microphones")
            geo = calib.estimate_geometry(self.cfg, self.recs, self.noise)
            beam, before, after = calib.tune(self.cfg, self.recs, geo, self.noise, prog)
            self.result = (geo, beam, before, after)
            GLib.idle_add(self._ui_results)
        except Exception as e:
            GLib.idle_add(self._ui_error, str(e))

    def _ui_prog(self, f, msg):
        self.an_prog.set_fraction(f)
        self.an_msg.set_label(msg)
        return False

    def _ui_error(self, msg):
        self.an_spin.set_spinning(False)
        self.an_msg.set_label(f"Error: {msg}\nRepeat the steps speaking louder.")
        return False

    def _ui_results(self):
        geo, beam, before, after = self.result
        pos = ", ".join(f"{p:+.1f}" for p in geo["positions_cm"])
        self.res_geo.set_label(f"Position of the microphones along the screen (cm): {pos}\n"
                               f"model residual {geo['residual_us']} µs")
        g = self.res_grid
        while (ch := g.get_first_child()) is not None:
            g.remove(ch)
        for col, h in enumerate(("Position", "Before", "After tuning")):
            g.attach(label(h, "heading"), col, 0, 1, 1)
        r = 1
        for st in self.steps:
            if st["id"] not in after:
                continue
            g.attach(label(st["title"], xalign=0), 0, r, 1, 1)
            g.attach(label(f"{before[st['id']]:+.1f} dB"), 1, r, 1, 1)
            w = label(f"{after[st['id']]:+.1f} dB", "success" if st["expect"] == "pass" else "accent")
            g.attach(w, 2, r, 1, 1)
            r += 1
        self.res_par.set_label(f"width {beam['width_deg']:.0f}°, slope {beam['slope_deg']:.0f}°, "
                               f"maximum attenuation {beam['floor_db']:.0f} dB")
        self.stack.set_visible_child_name("results")
        return False

    # ------------------------------------------------------------------ live test
    def _on_live(self, *_):
        geo, beam, *_ = self.result
        self.live_beam = dict(beam)
        self.sc_width.set_value(beam["width_deg"])
        self.sc_floor.set_value(beam["floor_db"])
        self.angle, self.inbeam, self.l_in, self.l_out = 0.0, 1.0, 0.0, 0.0
        self.stack.set_visible_child_name("live")
        self.cancel.clear()
        self.live = threading.Thread(target=self._live_loop, daemon=True)
        self.live.start()
        GLib.timeout_add(int(self.cfg["calibration"]["level_refresh_ms"]), self._live_ui)

    def _on_scale(self, key, v):
        if self.live is None:
            return
        self.live_beam[key] = float(v)
        self.live_changed = True

    def _live_loop(self):
        c = self.cfg["calibration"]
        blk = int(c["verify_block_ms"] * MS * self.rate)
        plug = chain.beam_plugin(self.cfg, self.live_beam)
        rec = pw.Recorder(self.cfg["audio"]["mic_node"], self.rate, self.nch, self.cfg["audio"]["record_latency"])
        a = c["verify_smooth"]
        e = calib.eps(self.cfg)
        self.live_changed = False
        try:
            while not self.cancel.is_set():
                x = rec.read(blk)
                if x is None:
                    break
                if self.live_changed:
                    plug.set(chain.beam_controls(self.live_beam))
                    self.live_changed = False
                y = plug.process(x)
                li = float(dsp.db(np.mean(x.mean(axis=1) ** 2), e))
                lo = float(dsp.db(np.mean(y ** 2), e))
                self.l_in = a * self.l_in + (1 - a) * li if self.l_in else li
                self.l_out = a * self.l_out + (1 - a) * lo if self.l_out else lo
                self.angle = plug.get("Angle (deg)")
                self.inbeam = plug.get("In Beam")
        finally:
            rec.close()
            plug.close()

    def _live_ui(self):
        if self.stack.get_visible_child_name() != "live":
            return False
        c = self.cfg["calibration"]
        self.lv_in.set_value(float(np.clip(1 - self.l_in / c["meter_floor_db"], 0, 1)))
        self.lv_out.set_value(float(np.clip(1 - self.l_out / c["meter_floor_db"], 0, 1)))
        speaking = self.l_in > (self.noise if self.noise is not None else c["meter_floor_db"]) + c["min_speech_db_over_noise"]
        if not speaking:
            self.lv_state.set_label("...")
        elif self.inbeam >= c["in_beam_threshold"]:
            self.lv_state.set_label(f"INSIDE THE BEAM  ({self.l_out - self.l_in:+.0f} dB)")
        else:
            self.lv_state.set_label(f"OUTSIDE THE BEAM  ({self.l_out - self.l_in:+.0f} dB)")
        self.da.queue_draw()
        return True

    def _draw_dial(self, area, cr, w, h):
        c = self.cfg["calibration"]
        cx, cy = w / 2, h * c["dial_center_y"]
        r = min(w / 2, h) * c["dial_radius"]
        fg = area.get_color()
        beam = getattr(self, "live_beam", self.cfg["beam"])

        def ang(d):   # 0 degrees = in front = up; +90 = right
            return math.radians(d) - math.pi / 2
        cr.set_source_rgba(fg.red, fg.green, fg.blue, c["dial_bg_alpha"])
        cr.arc(cx, cy, r, math.pi, 2 * math.pi)
        cr.fill()
        ok = c["dial_ok_rgba"]
        cr.set_source_rgba(*ok)
        cr.move_to(cx, cy)
        cr.arc(cx, cy, r, ang(beam["center_deg"] - beam["width_deg"]), ang(beam["center_deg"] + beam["width_deg"]))
        cr.close_path()
        cr.fill()
        sl = c["dial_slope_rgba"]
        cr.set_source_rgba(*sl)
        for s in (-1, 1):
            a0 = beam["center_deg"] + s * beam["width_deg"]
            a1 = a0 + s * beam["slope_deg"]
            cr.move_to(cx, cy)
            cr.arc(cx, cy, r, ang(min(a0, a1)), ang(max(a0, a1)))
            cr.close_path()
            cr.fill()
        cr.set_source_rgba(fg.red, fg.green, fg.blue, 1.0)
        cr.set_line_width(c["dial_needle_width"])
        lim = c["dial_angle_limit_deg"]
        a = ang(float(np.clip(getattr(self, "angle", 0.0), -lim, lim)))
        cr.move_to(cx, cy)
        cr.line_to(cx + r * math.cos(a), cy + r * math.sin(a))
        cr.stroke()
        cr.move_to(cx - r, cy + c["dial_text_gap"])
        cr.show_text("left")
        cr.move_to(cx + r - c["dial_text_right"], cy + c["dial_text_gap"])
        cr.show_text("right")
        cr.move_to(cx - c["dial_text_center"], cy - r - c["dial_text_gap_top"])
        cr.show_text("front")

    # ------------------------------------------------------------------ saving
    def _on_save(self, *_):
        self.cancel.set()
        geo, *_ = self.result
        self.cfg["beam"].update(self.live_beam)
        self.cfg["beam"]["front_us"] = geo["front_us"]
        self.cfg["beam"]["axis_us"] = geo["axis_us"]
        self.done_msg.set_label("Saving and applying...")
        self.bt_close.set_sensitive(False)
        self.done_spin.set_spinning(True)
        self.stack.set_visible_child_name("done")
        threading.Thread(target=self._save, daemon=True).start()

    def _save(self):
        log = []

        def say(m):
            log.append(m)
            GLib.idle_add(self.done_msg.set_label, "\n".join(log))
        try:
            if self.cfg["calibration"]["enroll_front_speech"]:
                say("updating the voiceprint with your voice from the front...")
                calib.enroll(self.cfg, calib.front_clips(self.cfg, self.recs), log=say)
            calib.apply(self.cfg, log=say)
            say("\nEverything saved and applied. You can close the window.")
        except BaseException as e:   # also SystemExit from the voiceprint checks
            say(f"Error: {e}")
            try:
                calib.apply(self.cfg, log=say)
            except Exception as e2:
                say(f"Error: {e2}")
        GLib.idle_add(self._saved)

    def _saved(self):
        self.done_spin.set_spinning(False)
        self.bt_close.set_sensitive(True)
        return False

    def _on_close(self, *_):
        self.cancel.set()
        return False


def main():
    app = Adw.Application(application_id=APP_ID)
    app.connect("activate", lambda a: Window(a).present())
    app.run([])
