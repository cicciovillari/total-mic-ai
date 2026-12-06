# Architecture

mic-ai adds three virtual microphones to PipeWire. Applications see them as normal input
devices; the real microphone array is only opened when one of them is in use.

| Virtual source (node name) | Description in the sound settings | Processing |
|---|---|---|
| `micai_voice` | Mic AI - Voice (noise removal) | average of the 4 microphones → DeepFilterNet |
| `micai_front` | Mic AI - Front (only in front) | directional filter (SRP-PHAT mask + MVDR) → DeepFilterNet |
| `micai_my_voice` | Mic AI - Only my voice | `micai_front` → speaker-verification gate (CAM++) |

## PipeWire graph

```mermaid
flowchart LR
    MIC["Real mic array<br/>alsa_input ... Mic1<br/>4 ch, 48 kHz"]

    subgraph CHAIN["mic-ai-chain.service: separate pipewire -c mic-ai.conf"]
        direction LR
        subgraph FC1["filter-chain 1"]
            VIN["micai_voice_in<br/>(capture, passive)"] --> MIX["builtin mixer<br/>mix_gains"] --> DFN1["DeepFilterNet<br/>LADSPA"]
        end
        subgraph FC2["filter-chain 2"]
            FIN["micai_front_in<br/>(capture, passive)"] --> BEAM["mic_ai_beam<br/>LADSPA, 4 in / 1 out"] --> DFN2["DeepFilterNet<br/>LADSPA"]
        end
        subgraph LB["loopback"]
            MVIN["micai_my_voice_in<br/>(stream, autoconnect=false)"] --> MVOUT
        end
        DFN1 --> VOUT["micai_voice<br/>Audio/Source"]
        DFN2 --> FOUT["micai_front<br/>Audio/Source"]
        MVOUT["micai_my_voice<br/>Audio/Source"]
    end

    subgraph SVC["mic-ai-myvoice.service (python)"]
        REC["pw-record<br/>from micai_front"] --> GATE["VAD + CAM++ embedding<br/>+ threshold, delay, gain ramp"] --> PLAY["pw-play<br/>micai_my_voice_play<br/>(autoconnect=false)"]
    end

    MIC --> VIN
    MIC --> FIN
    FOUT --> REC
    PLAY -- "pw-link" --> MVIN

    VOUT --> APP1["Apps: browser, Meet, Teams, Discord, OBS ..."]
    FOUT --> APP1
    MVOUT --> APP1
```

## Main ideas

**Separate PipeWire process.** The chain runs as its own `pipewire -c mic-ai.conf` process
(`mic-ai-chain.service`, bound to `pipewire.service`). Changing a parameter only restarts this
small process; the main PipeWire and WirePlumber are never restarted, so other audio keeps playing.

**Passive capture.** The capture streams of the two filter chains have `node.passive = true`.
A passive link does not keep the real microphone running: the array is opened only when an
application records from a virtual source.

**Only my voice without a fake sink.** The "only my voice" service waits (polling `pw-link`)
until someone records from `micai_my_voice`. Then it records `micai_front`, runs the gate, and
plays the result with `pw-play` into the loopback input `micai_my_voice_in`. Both the player and
the loopback input use `node.autoconnect = false` and are linked explicitly with `pw-link`, so no
extra output device ("sink") appears in the sound settings and nothing is routed to the speakers.
When nobody uses the source the service stops recording and costs nothing.

**One config file.** Every tunable is in `default.yaml` (shipped) merged with
`~/.config/mic-ai/config.yaml` (yours). `mic-ai setup` renders `~/.config/pipewire/mic-ai.conf`
from it. The C plugin has no tuning constants: every value arrives through LADSPA control ports.

## The directional filter (`src/beam/mic_ai_beam.c`)

A LADSPA plugin with 4 audio inputs and 1 output, STFT with a sqrt-Hann window and 50 % overlap.

1. **Delay model.** For each microphone `i`: `tau_i(theta) = Front_i + Axis_i * sin(theta)`,
   with `theta = 0` in front, `+90°` right, `-90°` left. `Front_i` and `Axis_i` (microseconds)
   come from calibration, so the exact positions of the microphones do not need to be known.
2. **Direction per bin.** A smoothed 4×4 cross-spectral matrix per bin; SRP-PHAT over a grid of
   angles using all 6 microphone pairs gives the dominant direction of every bin. Bins whose
   phase span is too small (low frequencies) carry no direction information.
3. **Mask.** 1 inside the beam (`|theta - center| <= width`), raised-cosine transition of width
   `slope`, then `floor_db`. Bins without direction information get the energy-weighted mean.
   Attack/release smoothing in time and a small smoothing across frequency avoid musical noise.
4. **Beamformer.** Delay-and-sum towards the beam centre, or MVDR (default) with a noise
   covariance learned only from the bins outside the beam, with diagonal loading for robustness.
   The output is the beamformer signal multiplied by the mask.

Control outputs (`Angle (deg)`, `In Beam`) feed the live dial in the calibration window.

A linear array cannot tell front from back: sound from behind the screen arrives with the same
delays as sound from in front, so "Behind" is only attenuated by the laptop body and by DeepFilterNet.

## Calibration (`mic-ai calibrate`)

1. Records a silence step (noise floor) and 8 speech positions (front, left/right 45° and 90°,
   behind, far, standing). Each step is checked: enough speech above the noise, energy in the
   voice band, no clipping.
2. GCC-PHAT on every microphone pair gives the delays; a weighted least-squares fit over all
   pairs and all known angles gives `front_us` and `axis_us` (and the microphone positions in cm).
3. Grid search over beam width, slope and floor: maximise the rejection of the side/back steps
   while keeping the loss on the front steps under `max_front_loss_db`.
4. Optional live test with a dial, then save. The front recordings are also used to refresh the
   voiceprint (`calibration.enroll_front_speech`).

Recordings are saved as `.npy` in `~/.local/share/mic-ai/calibration/<date>/` so the tuning can be
repeated with `mic-ai reanalyze DIR`.

## Only my voice (`micai/voice.py`, `micai/myvoice.py`)

- **Embeddings:** WeSpeaker CAM++ (VoxCeleb2, 512-dim) via onnxruntime, Kaldi-style 80-bin fbank
  computed in NumPy at 16 kHz.
- **Enrollment:** your audio file (and the front calibration steps) is cut into voiced 1.5 s
  segments, both raw and after DeepFilterNet (as in real use). Outliers are dropped, the centroid
  is the voiceprint. Thresholds for 0.6 / 1.0 / 1.5 s windows sit between your own
  cross-validated scores (low percentile) and the highest score of the impostor voices.
- **Gate:** block-wise energy VAD. At the start of a sentence, after `min_window_s` of speech, a
  worker thread scores growing windows (up to `max_window_s`) against the centroid. Scores are
  smoothed with hysteresis and hold time. The audio is delayed by `delay_ms` (200 ms) so the gate
  can open before the first syllable is lost. If you spoke within `continuity_s`, a new sentence
  opens at once and is checked afterwards.

## Files at runtime

| Path | What |
|---|---|
| `~/.local/share/mic-ai/src` | program |
| `~/.local/share/mic-ai/venv` | Python venv (`--system-site-packages`) |
| `~/.local/share/mic-ai/models/campplus.onnx` | CAM++ model |
| `~/.local/share/mic-ai/impostors/` | public impostor clips (MLS) |
| `~/.local/share/mic-ai/calibration/` | your calibration recordings |
| `~/.ladspa/` | `libdeep_filter_ladspa.so`, `mic_ai_beam.so` |
| `~/.config/mic-ai/config.yaml` | your configuration |
| `~/.config/mic-ai/voiceprint.npz` | your voiceprint |
| `~/.config/pipewire/mic-ai.conf` | generated PipeWire config |
| `~/.config/systemd/user/mic-ai-*.service` | user services |
