# Total Mic AI: smart microphone for Linux and PipeWire

**AI noise cancelling, beamforming and an experimental "only my voice" mode for Linux microphones — a Windows
Smart Microphone / Elevoc / NVIDIA Broadcast–style alternative on PipeWire.**

**Total Mic AI** (command: `mic-ai`) turns the built-in microphone array of a Linux laptop into a smart microphone. It adds
real-time **noise cancellation** (noise suppression with the **DeepFilterNet** neural network),
**beamforming** on the **microphone array** so only the person in front of the screen is heard,
and **speaker verification** for **voice isolation**: a microphone that only lets *your* voice
through. Everything runs locally as virtual microphones in **PipeWire**, using **LADSPA**
plugins, on **Ubuntu** with **GNOME** or any other desktop. Think of it as a free, open-source
**Krisp / NVIDIA Broadcast alternative** for a **Linux laptop**, built to replace the Elevoc
"Smart Microphone" features that some laptops ship with on Windows.

---

## Contents

- [Features](#features)
- [How it sounds and how it works](#how-it-sounds-and-how-it-works)
- [Problems this solves](#problems-this-solves)
- [Tested hardware](#tested-hardware)
- [Will it work on my laptop?](#will-it-work-on-my-laptop)
- [Requirements](#requirements)
- [Quick start](#quick-start)
- [Calibrate and enroll](#calibrate-and-enroll)
- [Everyday use](#everyday-use)
- [Configuration](#configuration)
- [How it works](#how-it-works)
- [CPU cost](#cpu-cost)
- [Privacy](#privacy)
- [Uninstall](#uninstall)
- [FAQ](#faq)
- [About me](#about-me)
- [Credits](#credits)
- [License](#license)

## Features

Three new microphones appear in your sound settings and in every application
(browser, Google Meet, Zoom, Teams, Discord, OBS, Audacity ...):

| Microphone | What you get |
|---|---|
| **Mic AI - Voice (noise removal)** | All voices, background noise removed: keyboard, fan, traffic, dog, kitchen, hum. |
| **Mic AI - Front (only in front)** | Only who sits in front of the screen. People on your left and right are attenuated by beamforming, then noise is removed. |
| **Mic AI - Only my voice** *(experimental)* | Tries to let only *your* voice through and mute other people talking near you. It does not work very well yet: see below. |

Also:

- **Zero cost when idle.** The real microphone is opened only when an application records from
  a Mic AI source. Nothing runs in the background otherwise.
- **Guided calibration** with a small GTK 4 / libadwaita window: it tells you where to stand,
  checks every recording, measures your microphone array and tunes the beam automatically.
  A live dial shows where your voice is coming from.
- **Safe with your system.** The chain runs in its own PipeWire process; mic-ai never restarts
  PipeWire or WirePlumber and never changes your default microphone unless you ask
  (`mic-ai mode`).
- **One YAML file** for every parameter, one command to apply (`mic-ai setup`).
- **User-level install**, no root, fully reversible.

## How it sounds and how it works

- **Voice**: the 4 microphones are averaged and passed through DeepFilterNet 3, a small neural
  network made for real-time speech enhancement at 48 kHz. Steady and sudden noises disappear;
  your voice stays natural (the maximum reduction is limited to 30 dB by default so it does not
  sound "underwater").
- **Front**: a C plugin estimates, for every frequency, the direction the sound comes from
  (SRP-PHAT over the 6 microphone pairs) and builds a mask that keeps only the front zone
  (about ±24° plus a soft edge after calibration). An MVDR beamformer learns the noise coming
  from outside the beam and cancels it. DeepFilterNet then cleans what is left.
- **Only my voice**: when someone speaks, a speaker-recognition network (WeSpeaker CAM++)
  compares the voice with your voiceprint. If it is you, the microphone opens; if not, it stays
  closed (−40 dB). The audio is delayed by 200 ms so the first syllable is not lost. Short pauses
  in your own speech do not close it.

  > ⚠️ **Experimental: it does not work very well yet.** In my tests the delay I measured is
  > higher than the configured 200 ms, and it is not always reliable at telling voices apart.
  > For calls today I use **Voice** or **Front**. Improvements and pull requests are welcome.

More detail and a diagram of the PipeWire graph: [docs/architecture.md](docs/architecture.md).

## Problems this solves

- **How do I remove background noise from my microphone on Linux / Ubuntu?**  
  Install mic-ai and choose the 'Mic AI - Voice' microphone: DeepFilterNet removes keyboard, fan, traffic and other noise, in every app.
- **Is there an NVIDIA Broadcast, Krisp or Windows 'Voice Focus' alternative for Linux?**  
  mic-ai gives AI noise suppression as a normal PipeWire microphone, on any CPU, without an NVIDIA GPU.
- **My laptop has several microphones: can Linux use them to pick only the person in front?**  
  The 'Front' source uses beamforming on the microphone array; docs/hardware.md explains how to calibrate it for other laptops.
- **Noise suppression for Zoom, Teams, Google Meet, Discord or OBS on Linux.**  
  Select 'Mic AI - Voice' in the app or as the default input: it works everywhere because it is a PipeWire source.
- **I tried noise-suppression-for-voice / EasyEffects and want something simpler or better.**  
  mic-ai sets up the PipeWire graph for you, uses DeepFilterNet, and only opens the real microphone while an app records.

Not sure it fits your PC? See [Will it work on my laptop?](#will-it-work-on-my-laptop) or ask your AI assistant to read [AGENTS.md](AGENTS.md).

## Tested hardware

| Laptop | Microphone | OS |
|---|---|---|
| Lenovo Yoga Pro 7 14IMH9 (83E2), Intel Core Ultra 7 155H | built-in 4-mic array (Intel SOF), 48 kHz | Ubuntu 26.04, PipeWire, GNOME |

## Will it work on my laptop?

- **Laptops like the one above** (recent Intel laptops with a 4-microphone array above the
  screen): very likely all three microphones work after you set the microphone name and run
  the calibration.
- **Similar laptops with a multi-microphone array**: likely. The calibration measures the
  array itself, you do not need to know where the microphones are. 4 microphones are supported
  out of the box; 2 or more than 4 need a small change in the C plugin
  (see [docs/hardware.md](docs/hardware.md)).
- **Any PC with PipeWire** (desktop, USB microphone, headset, single-mic laptop): the **Voice**
  noise removal and **Only my voice** work with any microphone. Only **Front** needs an array.
- **Everyone else**: the code is small and documented. Use it as inspiration for your own
  PipeWire filter chains, LADSPA plugins or speaker gates.

## Requirements

- Linux with **PipeWire** (0.3.x or 1.x) and **WirePlumber**, systemd user session.
- x86_64 or aarch64 (the prebuilt DeepFilterNet LADSPA plugin is available for both).
- Python 3.10 or newer with NumPy and PyYAML, `python3-venv`.
- `gcc`, `curl`, `ffmpeg`, the PipeWire tools (`pw-record`, `pw-play`, `pw-link`, `pw-dump`,
  `wpctl`).
- For the calibration window: GTK 4 and libadwaita for Python (optional, a terminal mode exists).

On Ubuntu / Debian:

```bash
sudo apt install python3-venv python3-numpy python3-yaml python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 \
                 gcc curl ffmpeg pipewire-bin wireplumber
```

The installer adds `onnxruntime` and `scipy` in a private virtual environment, and downloads
the DeepFilterNet plugin (52 MB) and the CAM++ model (29 MB) from their official sources, with
pinned versions and sha256 checks.

## Quick start

```bash
git clone https://github.com/cicciovillari/total-mic-ai.git
cd total-mic-ai
./install.sh
mic-ai status
```

`mic-ai status` should list `micai_voice`, `micai_front` and `micai_my_voice` as present.
Open your sound settings (or any app) and choose **Mic AI - Voice**: noise removal works
immediately, without calibration.

If your laptop is not a Yoga Pro 7, tell mic-ai which microphone to use first
([docs/hardware.md](docs/hardware.md)):

```bash
wpctl status                                   # find your internal microphone
mic-ai set audio.mic_node <node.name>          # and its channel count if it is not 4
```

## Calibrate and enroll

**Calibrate** (needed for *Front*, about 3 minutes):

```bash
mic-ai calibrate              # or "Microphone Calibration" in the app grid
mic-ai calibrate --terminal   # without a window
```

The window guides you through 9 short steps: silence, then speaking from the front, the sides,
behind the screen, farther away and standing. Each recording is checked (enough voice, no
clipping, quiet silence). At the end mic-ai computes the microphone positions, tunes the beam,
lets you try it live and applies it with one click.

**Enroll your voice** (needed for *Only my voice*):

1. Record 1-2 minutes of your normal voice with this laptop, in a quiet room. Read a text or
   talk about anything. For example:

   ```bash
   pw-record --channels 1 ~/Desktop/voice.wav     # Ctrl+C to stop
   ```

2. Create the voiceprint:

   ```bash
   mic-ai enroll --file ~/Desktop/voice.wav
   ```

mic-ai cuts the recording into voiced segments, builds your voiceprint and chooses the
thresholds by comparing you with a set of public voices of other people (downloaded by the
installer from the Multilingual LibriSpeech corpus). The calibration also adds your front
recordings to the voiceprint. You can delete the audio file afterwards.

## Everyday use

Choose a Mic AI microphone in the application, or make one the system default:

```bash
mic-ai mode voice      # or: front | my-voice | off (back to the real microphone)
mic-ai status          # services, calibration, voiceprint, sources, default
```

## Configuration

Your settings are in `~/.config/mic-ai/config.yaml`; every missing key falls back to
[`src/micai/default.yaml`](src/micai/default.yaml), which documents every value.

```bash
mic-ai set dfn.controls."Attenuation Limit (dB)" 20   # gentler noise removal
mic-ai set beam.width_deg 35                          # wider front zone
mic-ai set myvoice.delay_ms 150                       # less latency for "only my voice"
```

`mic-ai set` saves, regenerates the PipeWire config and restarts only the mic-ai chain.
If you edit the file by hand, run `mic-ai setup`. Full list and advice:
[docs/tuning.md](docs/tuning.md).

## How it works

```
real 4-mic array ──┬─► average ─────────► DeepFilterNet ─► Mic AI - Voice
   (passive)       └─► beam (C, MVDR) ──► DeepFilterNet ─► Mic AI - Front ─► CAM++ gate ─► Mic AI - Only my voice
```

- A separate `pipewire -c mic-ai.conf` process (`mic-ai-chain.service`) hosts two
  `filter-chain` modules and one `loopback`. The config is generated from your YAML.
- Captures are **passive**: the real microphone starts only when a Mic AI source has a reader.
- The "only my voice" service (`mic-ai-myvoice.service`) waits until an application records
  from it, then reads *Front*, runs the speaker gate in Python and writes into the loopback.
  Its streams are linked with `pw-link` and use `autoconnect=false`, so no extra speaker or
  sink shows up in your sound settings.
- The beamformer is a LADSPA plugin written in C (`src/beam/mic_ai_beam.c`), built on your
  machine with `-O3 -march=native`.

Diagram, algorithms and file locations: [docs/architecture.md](docs/architecture.md).

## CPU cost

Measured on an Intel Core Ultra 7 155H ([docs/benchmarks.md](docs/benchmarks.md)):

| | CPU |
|---|---|
| No Mic AI source in use | 0 |
| Voice or Front in use (DeepFilterNet) | about **36 % of one core** |
| Beamformer | about 1 % of one core |
| Only my voice | + about 15 ms of CAM++ per check, only while someone speaks |

Latency: about 50 ms for Voice/Front. Only my voice adds a look-ahead set to 200 ms, but the
delay I measured is higher than that (experimental feature).

## Privacy

- **Everything runs locally.** No audio, voiceprint or statistics ever leave your computer.
  mic-ai has no network code; only the installer downloads the plugin, the model and the
  public impostor voices.
- **Your voiceprint stays on your PC** in `~/.config/mic-ai/voiceprint.npz` (a 512-number
  embedding plus segment embeddings, not audio). Calibration recordings are in
  `~/.local/share/mic-ai/calibration/`. Delete them whenever you want, or run
  `./uninstall.sh --purge`.
- Never share these files: they are biometric data. The `.gitignore` of this repository
  excludes them.

## Uninstall

```bash
./uninstall.sh            # removes program, plugins, model, services; keeps your config and voiceprint
./uninstall.sh --purge    # removes everything, including config, voiceprint and recordings
```

## FAQ

**Does it work with Zoom / Meet / Teams / Discord / OBS?**
Yes. Any application that records from PipeWire, PulseAudio or JACK sees the Mic AI
microphones. Disable the application's own noise suppression to avoid double processing.

**Do I need an NVIDIA GPU?**
No. Everything runs on the CPU.

**Do I have to calibrate?**
Only for *Front* (and it improves *Only my voice*, which uses Front). *Voice* works right away.

**Someone behind my screen is still heard on *Front*.**
A row of microphones cannot tell front from back. *Only my voice* is meant for this case, but
it is still experimental.

**Does *Only my voice* work in any language?**
Yes. Speaker recognition looks at the voice, not at the words. The impostor voices are in
Italian, but any speech works; you can add your own files in
`~/.local/share/mic-ai/impostors/`.

**Is there latency?**
About 50 ms on *Voice* and *Front*, which is fine for calls. *Only my voice* adds a look-ahead
of 200 ms (configurable) so it can decide before opening; in practice the measured delay is
higher than 200 ms, so it is not yet good for live calls.

**Can I use it on a desktop PC with a USB microphone?**
Yes for *Voice* and *Only my voice*: set `audio.mic_node`, `audio.channels: 1`,
`audio.positions: [MONO]`, `audio.mix_gains: [1.0]`, and `myvoice.source: micai_voice`.

**Will it break my audio?**
No. It runs in a separate process and never restarts PipeWire or WirePlumber. If something goes
wrong, choose your normal microphone or run `./uninstall.sh`.

**Why not EasyEffects / NoiseTorch?**
They are great for noise removal. mic-ai adds what they do not do: beamforming on the laptop
array, a calibration for your hardware and a speaker-verification gate.

More answers: [docs/troubleshooting.md](docs/troubleshooting.md).

## About me

Hi, I'm [Francesco Villari](https://github.com/cicciovillari). I studied Automation
Engineering at the University of Bologna, where I focused on robotics and
computer vision, and I work as a control engineer in the construction
equipment industry.

On Windows my laptop had a smart microphone that removed background noise
and focused on my voice. On Linux the same microphones picked up everything:
keyboard, fans, people around me. I wanted that feature back, running fully
on my PC, for every app that uses the microphone. That is Total Mic AI.

I came up with the idea, set the direction, defined the benchmarks and the
guidelines for orchestrating the work. The implementation was done with
Claude Opus and Claude Sonnet (Anthropic), following my directions, and
every version was tested on my own laptop.

## Credits

Built on the work of others:

- [DeepFilterNet](https://github.com/Rikorose/DeepFilterNet) by Hendrik Schröter et al.
  (MIT / Apache-2.0): real-time speech enhancement and its LADSPA plugin.
- [WeSpeaker](https://github.com/wenet-e2e/wespeaker) (Apache-2.0) and the
  [CAM++ VoxCeleb model](https://huggingface.co/Wespeaker/wespeaker-voxceleb-campplus)
  (Wang et al., Interspeech 2023).
- [Multilingual LibriSpeech](https://www.openslr.org/94/) (Pratap et al., 2020, CC BY 4.0)
  for the impostor voices, from LibriVox public-domain recordings.
- [PipeWire](https://pipewire.org/), WirePlumber, onnxruntime, SciPy, NumPy, GTK and libadwaita.

## License

MIT for the code in this repository, see [LICENSE](LICENSE). Downloaded components keep
their own licenses (listed in the LICENSE file).

---

Keywords: noise cancellation, noise suppression, AI noise removal, DeepFilterNet, beamforming,
microphone array, MVDR, speaker verification, voice isolation, PipeWire, LADSPA, Linux laptop,
Ubuntu, GNOME, Krisp alternative, NVIDIA Broadcast alternative, Elevoc Smart Microphone.
