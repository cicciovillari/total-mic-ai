# Contributing

Thanks for your interest! Bug reports, hardware reports and pull requests are welcome.

## Hardware reports

The most useful contribution is a report from another laptop: model, `node.name` and channel
count of the microphone (`wpctl inspect <id>`), the microphone positions printed by
`mic-ai calibrate`, and whether Voice / Front / Only my voice work. See
[docs/hardware.md](docs/hardware.md).

## Bug reports

Please include `mic-ai status`, the output of
`journalctl --user -u mic-ai-chain.service -u mic-ai-myvoice.service -n 100`, your distribution,
PipeWire version (`pipewire --version`) and your `~/.config/mic-ai/config.yaml` **without** private
paths. Never attach your voiceprint or calibration recordings: they are biometric data.

## Pull requests

- Keep the rule of the project: **no hard-coded tunables**. Gains, thresholds, times, windows,
  epsilons and sizes go in `src/micai/default.yaml`; the C plugin receives every value through a
  control port. Only pure math, unit conversions with a name and interface codes stay in code.
- Comments, docstrings, messages and docs in simple English.
- No binaries, models, audio files or personal data in the repository.
- Before sending, run the checks:

```bash
bash -n install.sh uninstall.sh scripts/fetch-impostors.sh
python3 -m py_compile src/mic_ai.py src/micai/*.py scripts/fetch_impostors.py
gcc -fsyntax-only -Wall src/beam/mic_ai_beam.c
python3 -c "import yaml; yaml.safe_load(open('src/micai/default.yaml')); yaml.safe_load(open('scripts/impostors.yaml'))"
```

By contributing you agree that your contribution is licensed under the MIT license of the project.
