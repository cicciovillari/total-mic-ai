# Tuning

All values live in YAML. `src/micai/default.yaml` holds the defaults (do not edit it);
`~/.config/mic-ai/config.yaml` holds yours and wins. Missing keys fall back to the defaults.

Two ways to change a value:

```bash
mic-ai set beam.width_deg 30          # changes one key, saves, regenerates and restarts the chain
$EDITOR ~/.config/mic-ai/config.yaml  # then: mic-ai setup
```

`mic-ai setup` only restarts `mic-ai-chain.service` (and the "only my voice" service if a
voiceprint exists). Applications that were recording may need to reselect the microphone.

## Noise removal (DeepFilterNet), section `dfn.controls`

| Key | Default | Effect |
|---|---|---|
| `Attenuation Limit (dB)` | 30 | Maximum noise reduction. Lower (e.g. 15-20) sounds more natural and keeps more room tone; higher removes more but can make the voice thinner. |
| `Min processing threshold (dB)` | -10 | Below this local SNR DeepFilterNet treats the frame as noise only. |
| `Max ERB processing threshold (dB)` | 30 | Above this SNR the ERB (coarse) stage is skipped. |
| `Max DF processing threshold (dB)` | 20 | Above this SNR the deep-filtering (fine) stage is skipped. |
| `Min Processing Buffer (frames)` | 0 | Extra buffering; leave at 0 for the lowest latency. |
| `Post Filter Beta` | 0 | Optional post filter (0 = off). Small values (e.g. 0.02) remove a bit more residual noise. |

These are the control ports of the upstream `deep_filter_mono` LADSPA plugin.

## Directional filter, section `beam`

`mic-ai calibrate` sets `front_us`, `axis_us`, `width_deg`, `slope_deg` and `floor_db`.
You normally only touch the first three rows below.

| Key | Default | Effect |
|---|---|---|
| `width_deg` | 25 | Half-width of the zone that passes untouched. Wider = you can move more, less rejection. |
| `slope_deg` | 25 | Soft transition after the edge. Small = sharper rejection, more risk of artefacts at the edge. |
| `floor_db` | -22 | Attenuation outside the beam (before DeepFilterNet). |
| `center_deg` | 0 | Beam direction (0 = in front, negative = left). |
| `mvdr` | true | MVDR beamformer; `false` = delay-and-sum (more natural, less rejection). |
| `mvdr_loading` | 0.15 | Diagonal loading. Higher = more robust and natural, lower = more aggressive nulls. |
| `noise_time_ms` | 400 | Memory of the noise covariance used by MVDR. |
| `freq_min_hz`, `freq_max_hz` | 250, 7000 | Band used to estimate the direction. |
| `min_phase_rad` | 0.3 | Bins with less phase span have no direction information (they get the average mask). |
| `cross_spectrum_ms` | 25 | Smoothing of the cross-spectra for the direction estimate. |
| `mask_attack_ms`, `mask_release_ms` | 8, 40 | Mask smoothing in time. Longer release = fewer artefacts, slower rejection. |
| `freq_smooth_bins` | 2 | Mask smoothing across frequency. |
| `grid_step_deg` | 3 | Resolution of the SRP-PHAT angle grid. |
| `fft_size` | 1024 | STFT size (rounded to a power of 2). Latency of the beam = `fft_size / 2` samples (10.7 ms at 48 kHz). |
| `bypass` | false | Pass the delay-and-sum signal without masking. |

The calibration search space is in `calibration.tuning` (`widths_deg`, `slopes_deg`, `floors_db`,
`max_front_loss_db`, weights and penalty).

## Only my voice, sections `myvoice` and `speaker.enroll`

| Key | Default | Effect |
|---|---|---|
| `myvoice.delay_ms` | 200 | Look-ahead. Larger = the first syllable is never cut, but more latency. |
| `myvoice.min_window_s` | 0.5 | Speech needed before the first decision. |
| `myvoice.max_window_s` | 1.5 | Longest window scored. |
| `myvoice.continuity_s` | 4.0 | If you spoke within this time, a new sentence opens at once. |
| `myvoice.hysteresis` | 0.08 | Gap between opening and closing scores. |
| `myvoice.hold_ms` | 600 | Minimum open time after a positive decision. |
| `myvoice.floor_db` | -40 | Attenuation when closed. |
| `myvoice.vad_db` | -50 | Speech level (dBFS, after DeepFilterNet). |
| `myvoice.source` | `micai_front` | Input of the gate. Use `micai_voice` if you do not want the beam. |
| `speaker.enroll.margin` | 0.5 | Where the threshold sits between the impostors (0) and you (1), see below. |
| `speaker.enroll.own_percentile` | 10 | Low percentile of your own scores used as "you". |
| `speaker.enroll.threshold_min/max` | 0.25 / 0.6 | Clamp of the thresholds. |

Threshold = `others_max + margin * (own_percentile_score - others_max)`, clamped. With
`margin: 0` the threshold sits on the highest impostor score (accepts you more easily); with
`margin: 1` it sits on your low percentile (rejects others more strongly). After changing
`speaker.enroll.*` run `mic-ai enroll` again.

Tips:

- **It cuts me off:** lower `own_percentile` (e.g. 5), lower `margin`, raise `hold_ms`,
  or enroll with a longer and more varied recording.
- **It lets other people through:** raise `margin`, add more impostor files (other people,
  ideally same language and gender) to `~/.local/share/mic-ai/impostors`, then enroll again.

## Microphone and audio, section `audio`

`mic_node`, `channels`, `positions` and `rate` describe the real microphone. See
[hardware.md](hardware.md) to adapt them to another laptop. `mix_gains` sets the average used by
the "voice" source (e.g. `[0.5, 0.5, 0, 0]` to use only two microphones).
