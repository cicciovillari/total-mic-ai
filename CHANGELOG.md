# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-06

First public release.

### Added
- Three virtual PipeWire microphones: **Voice** (DeepFilterNet noise removal), **Front**
  (4-microphone beamforming with SRP-PHAT mask + MVDR, then DeepFilterNet) and
  **Only my voice** (speaker-verification gate with WeSpeaker CAM++), experimental: the measured delay is higher than the configured 200 ms.
- `mic_ai_beam` LADSPA plugin in C, all parameters from control ports.
- Guided calibration (GTK 4 / libadwaita window or `--terminal`): quality checks, delay
  estimation with GCC-PHAT, automatic beam tuning, live test with a direction dial.
- `mic-ai enroll`: voiceprint from an audio file with thresholds per window length, set
  against public impostor voices.
- `mic-ai setup | mode | set | status | build | reanalyze | myvoice` commands.
- Separate PipeWire process for the chain (`mic-ai-chain.service`), passive capture,
  "only my voice" service that idles until the source is used.
- User-level `install.sh` / `uninstall.sh` with pinned, sha256-checked downloads of
  DeepFilterNet 0.5.6 (LADSPA) and CAM++ (ONNX).
- `scripts/fetch-impostors.sh`: impostor clips from Multilingual LibriSpeech (CC BY 4.0).
- Documentation: architecture, tuning, benchmarks, troubleshooting, hardware.

### Changed (compared with the private pre-release)
- All user-visible names are now in English:
  - source nodes `mic_ai_voci` → `micai_voice`, `mic_ai_frontale` → `micai_front`,
    `mic_ai_mia_voce` → `micai_my_voice`, with English descriptions;
  - config keys `sources.voci/frontale/mia_voce` → `sources.voice/front/my_voice`;
  - CLI modes `voci | frontale | mia-voce` → `voice | front | my-voice`;
  - calibration step ids (`silenzio`, `fronte`, ... → `silence`, `front`, ...). Calibration
    recordings saved with the old ids cannot be used with `mic-ai reanalyze`.
- A user config that still contains the old source names is migrated on load (the old
  `sources` block, calibration steps and `myvoice.source` are replaced by the new defaults).
  Applications that had selected an old source must select the new one.
- Desktop file id `io.github.cicciovillari.MicAi`.
- The old `config.json` migration was removed.
