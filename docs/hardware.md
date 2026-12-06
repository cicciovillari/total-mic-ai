# Hardware: adapting mic-ai to other laptops

## Tested

| Laptop | Microphones | PipeWire node | Status |
|---|---|---|---|
| Lenovo Yoga Pro 7 14IMH9 (83E2), Core Ultra 7 155H, Ubuntu 26.04 | 4 digital mics in a row above the screen, about 9 cm wide, 2.2 cm spacing (measured by calibration) | `alsa_input.pci-0000_00_1f.3-platform-skl_hda_dsp_generic.HiFi__Mic1__source`, 4 ch, 48 kHz | everything works |

Please open an issue or a pull request with your laptop model and results to extend this table.

## What depends on the hardware

| Feature | Needs |
|---|---|
| **Voice** (noise removal) | any microphone PipeWire can see: 1, 2, 4 ... channels |
| **Front** (beamforming) | exactly 4 microphones in a row (the plugin is built for 4 inputs) |
| **Only my voice** | any microphone; it uses Front by default, set `myvoice.source: micai_voice` otherwise |

## Step 1: find your microphone node

```bash
wpctl status                      # look at "Sources", note the ID of the internal microphone
wpctl inspect <ID> | grep -E 'node.name|audio.channels|audio.position'
```

or

```bash
pw-dump | grep -o '"node.name": "alsa_input[^"]*"'
```

Laptops with an Intel digital microphone array (SOF driver) usually show a source with
"Digital Microphone" or "Mic1" in its name and 2 or 4 channels. Pick the one that is the
internal array, not a headset.

Put the values in `~/.config/mic-ai/config.yaml`:

```yaml
audio:
  mic_node: alsa_input.pci-XXXX.HiFi__Mic1__source   # your node.name
  channels: 4                                        # audio.channels
  positions: [FL, FR, RL, RR]                        # audio.position, one per channel
  mix_gains: [0.25, 0.25, 0.25, 0.25]                # one gain per channel, sum = 1
```

then `mic-ai setup` and `mic-ai status`.

## Step 2: check the channels

Record a few seconds and look at every channel:

```bash
pw-record --target <mic_node> --channels 4 --format f32 /tmp/array.wav
```

All channels must contain sound with similar levels. If one is silent or much louder, the
driver is mixing or muting channels: fix that first (alsamixer, UCM profile) before trying the beam.

## Step 3: calibrate (this is where the geometry comes from)

You do **not** need to measure the microphone positions. `mic-ai calibrate` learns, for each
microphone, two delays in microseconds:

```
tau_i(theta) = front_us[i] + axis_us[i] * sin(theta)
```

- `axis_us[i]` is the position along the row divided by the speed of sound
  (e.g. 2.2 cm → 64 µs). The calibration window shows the positions it found in cm.
- `front_us[i]` absorbs small offsets (microphones not exactly on a line, different paths
  through the case, driver channel skew).

The calibration also tells you if the model fits: a residual of a few tens of µs is good.
Much larger values mean the channels are not what you expect (wrong order, mixed channels,
a microphone facing another way).

The model assumes a **row of microphones along the screen edge**, facing the user, with the
user roughly in the horizontal plane. This is the usual layout on laptops. Arrays with
microphones on two different edges, or on the keyboard deck, can still work but rejection will
be lower; the left/right axis is always the line through the microphones.

### Channel order

The order of the channels does not matter: the delays are learned per channel. The positions
shown by the calibration may look shuffled (e.g. `+2.2, -2.3, -4.5, +4.5`): that is normal.

### Mirrored or rotated arrays

If "left" and "right" appear swapped in the live dial, the array is wired in the opposite
order. Nothing to change: the beam is centred at 0° and is symmetric. If you want to steer it,
use `beam.center_deg` with the sign shown by the dial.

## Laptops with 2 microphones

- **Voice** works as is: `channels: 2`, `positions: [FL, FR]`, `mix_gains: [0.5, 0.5]`.
- **Only my voice** works: set `myvoice.source: micai_voice`.
- **Front** needs code changes, because the plugin is compiled for 4 inputs. In
  `src/beam/mic_ai_beam.c` change `NMIC`, `NPAIR` (`NMIC*(NMIC-1)/2`), `NUPPER`
  (`NMIC*(NMIC+1)/2`), the pair tables `PI_`/`PJ_`, the port enum, `pdesc` and `pnames`
  (In/Front/Axis ports per microphone), and the input array in `run()`; then `mic-ai build`.
  With only 2 microphones there is a single pair, so the direction estimate is coarser; expect
  less rejection than with 4.

## Laptops with more than 4 microphones

Same changes as above with a larger `NMIC`. `chain.py` already generates one `In N` port per
channel and one `Front N (us)` / `Axis N (us)` control per microphone, and calibration solves
for any number of channels.

## Other sample rates

`audio.rate` is used for the whole chain. DeepFilterNet works at 48 kHz; keep 48000.

## If you get it working

Please share the laptop model, `node.name`, channel count and the positions found by the
calibration in an issue, so others can start from your values.
