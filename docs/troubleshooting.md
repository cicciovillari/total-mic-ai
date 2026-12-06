# Troubleshooting

Start with:

```bash
mic-ai status
systemctl --user status mic-ai-chain.service mic-ai-myvoice.service
journalctl --user -u mic-ai-chain.service -u mic-ai-myvoice.service -n 50
```

## The virtual microphones do not appear

- `mic-ai status` says `MISSING`: the chain is not running. Run `mic-ai setup` and look at
  `journalctl --user -u mic-ai-chain.service`.
- `could not load ... libdeep_filter_ladspa.so`: run `./install.sh` again (it re-downloads and
  checks the plugin). `mic_ai_beam.so` missing: `mic-ai build` (needs `gcc`).
- The config file is missing: `ls ~/.config/pipewire/mic-ai.conf`; `mic-ai setup` creates it.

## The virtual microphones exist but are silent

- `audio.mic_node` does not match your microphone. List the sources:
  `wpctl status` (Sources section) or
  `pw-dump | grep -o '"node.name": "alsa_input[^"]*"'`, then
  `mic-ai set audio.mic_node <name>`. See [hardware.md](hardware.md).
- The channel count is wrong (`audio.channels`, `audio.positions`).
- The real microphone is muted or at 0 % in the sound settings / `alsamixer`. The virtual
  sources follow the hardware level.
- Test the raw array: `pw-record --target <mic_node> --channels 4 /tmp/test.wav` and listen.

## "Front" passes everything or cuts my voice

- Run `mic-ai calibrate`. Before calibration `axis_us` is all zeros and the beam has no
  direction (`mic-ai status` shows `calibration NO`).
- Sit where you sat for the "In front" steps. The beam is relative to the screen, not to you.
- Widen the beam: `mic-ai set beam.width_deg 35`.
- Someone behind the screen is not rejected: that is a limit of a linear array (see
  [architecture.md](architecture.md)). "Only my voice" is meant for this, but it is still experimental.

## "Only my voice" never opens or cuts words

- `mic-ai status` must show a voiceprint. If not: `mic-ai enroll --file my_voice.wav`.
- Enroll with at least 1-2 minutes of normal speech, recorded with this laptop, in a quiet room.
- Check the service log: `journalctl --user -u mic-ai-myvoice.service -f` and run it by hand in
  verbose mode to see the state and similarity:
  `systemctl --user stop mic-ai-myvoice.service; mic-ai myvoice -v`.
- See the tips in [tuning.md](tuning.md#only-my-voice-sections-myvoice-and-speakerenroll).

## "too little speech" during enroll

The file has fewer than `speaker.enroll.min_segments` voiced 1.5 s segments. Use a longer file
with continuous speech, or check that the file actually contains audio (`ffprobe file`).

## The calibration window does not open

It needs GTK 4 and libadwaita for Python:
`sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1`. Without them use
`mic-ai calibrate --terminal`.

## Calibration says "I cannot hear you well enough"

Speak continuously for the whole bar, a bit louder, and make sure the silence step was really
quiet (it sets the reference). Fans or music during the silence step make every later step fail.

## High CPU

Only the virtual source that is being used costs CPU. DeepFilterNet takes about a third of a
core; this is normal. If two applications record two different virtual sources, both chains run.

## Audio crackles

Raise the quantum of the chain, e.g. start applications with `PIPEWIRE_QUANTUM=1024/48000`,
or check `pw-top` for xruns. DeepFilterNet needs a CPU core that is not throttled.

## Undo everything

`./uninstall.sh` (keeps your config and voiceprint) or `./uninstall.sh --purge`.
WirePlumber picks another default microphone automatically if a mic-ai source was the default.
