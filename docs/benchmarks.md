# Benchmarks

Machine: Lenovo Yoga Pro 7 14IMH9 (83E2), Intel Core Ultra 7 155H, Ubuntu 26.04, PipeWire,
built-in 4-microphone array at 48 kHz. Numbers are from one machine and one room; they are
meant as an order of magnitude, not as a lab measurement.

## CPU

| Part | Cost | How it was measured |
|---|---|---|
| DeepFilterNet (one virtual source in use) | **about 36 % of one core** | live, `top` on the chain process while recording |
| DeepFilterNet, offline | 33.7 % of one core | 64 s of audio through the LADSPA plugin, process CPU time / audio time |
| Directional filter `mic_ai_beam` | about 1 % of one core | same offline method (includes the Python host overhead) |
| CAM++ embedding, 1.5 s window | about 15 ms wall time per call | offline, onnxruntime CPU provider, 2 intra-op threads |
| Nothing in use | 0 | capture is passive, the "only my voice" service only polls `pw-link` once per second |

The "only my voice" gate scores at most one window every `decision_ms` (150 ms) and only while
someone is speaking. onnxruntime worker threads spin while waiting, so the process CPU time per
call (about 60-160 ms for 0.6-1.5 s windows) is higher than the wall time; the live CPU cost of
this service was not measured separately.

## Latency

| Part | Latency |
|---|---|
| `mic_ai_beam` | `fft_size / 2` = 512 samples = 10.7 ms at 48 kHz |
| DeepFilterNet | about 40 ms (model look-ahead + framing, upstream figure) |
| "Only my voice" gate (experimental) | configured: + `delay_ms` = 200 ms (look-ahead for the decision) + `prefill_ms` = 40 ms buffer. **Measured: higher than 200 ms**, not yet good for live calls |

## Calibration result (one session)

Microphone positions found by calibration, along the screen edge (cm, relative to the array
centre, in channel order 1-4): **+2.2, -2.3, -4.5, +4.5**, i.e. a linear array about 9 cm long
with about 2.2 cm spacing. Fit residual: 10 µs.

Tuned beam: width 24°, slope 10°, floor -32 dB, MVDR on.

Speech energy of the beam output relative to the unfiltered microphone average, measured on the
calibration recordings (before DeepFilterNet, which removes noise but not voices):

| Position | MVDR (default) | Delay-and-sum |
|---|---|---|
| In front, 50 cm | -1.0 dB | 0.0 dB |
| In front, 1.5 m | -1.6 dB | -0.1 dB |
| In front, standing 1 m | -1.0 dB | -0.1 dB |
| Left 45° | -2.1 dB | -0.5 dB |
| Right 45° | -4.0 dB | -1.8 dB |
| Left 90° | -6.1 dB | -4.1 dB |
| Right 90° | -16.1 dB | -12.5 dB |
| Behind | -0.9 dB | -0.1 dB |

Reading the table:

- The front positions keep almost all of their level (≤ 1.6 dB loss).
- Side speakers are attenuated, much more on one side than the other in this session. The
  average over a recording includes reflections from the room, which arrive from all
  directions and limit the measured rejection.
- **Behind** is not rejected: a linear array cannot tell front from back (same delays). Use the
  "only my voice" source if people talk behind your screen.

## Speaker verification thresholds

Default limits: thresholds are clamped between 0.25 and 0.6 cosine similarity
(`speaker.enroll.threshold_min/max`), with one threshold per window length (0.6, 1.0 and 1.5 s).
`mic-ai enroll` prints, for every window, the mean and low percentile of your own
cross-validated scores, the mean and maximum of the impostor scores and the chosen threshold,
and `mic-ai status` shows the thresholds in use.

## Reproduce

```bash
mic-ai calibrate          # prints before/after dB for every position at the end
mic-ai reanalyze ~/.local/share/mic-ai/calibration/<date>   # repeat the tuning (also applies it)
top -p "$(pgrep -f 'pipewire -c mic-ai.conf')"            # CPU of the chain while recording
```
