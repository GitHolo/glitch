# glitch

this is a python script (plus a little tkinter gui) for destroying images without making them completely unreadable. it mixes pixel sorting, jpeg byte corruption, rgb splitting, vhs scan tears, and random block garbage, then pulls the original edges and details back over the top so you can still tell what the picture actually is.... mostly.

it also stops overwriting your stuff. whenever `glitched_output.png` already exists, it moves the old one into `outputs/old0.png`, `old1.png`, etc. so you don't have to keep renaming files by hand.

| before | after |
| :---: | :---: |
| ![before](assets/img_before.png) | ![after](assets/img_after.png) |

### setup

**1. dependencies**
you need python. obviously.
open your terminal in the folder and run:

```sh
pip install pillow numpy
```

tkinter is used for the gui and already comes with python on windows. if you're on linux and it complains, install `python3-tk` through your package manager.

**2. running the gui**
if you just want sliders, presets, live side-by-side preview, and a browser for your saved outputs, run:

```sh
python glitch_gui.py
```

or `python glitch.py --gui`.
every slider has a little `i` next to it — hover over it if you want to see step by step what that specific glitch is actually doing to your pixels.

**3. running it from terminal / config**
if you don't care about the gui, open `glitch.py`, edit `INPUT_IMAGE`, `CORE_PRESERVE`, and `SELECTED_EFFECTS` near the bottom, and run:

```sh
python glitch.py
```

or pick stuff interactively in the terminal with:

```sh
python glitch.py -i
```

or pass flags straight to it if you're lazy:

```sh
python glitch.py input.png -p meltdown
python glitch.py input.png -e interval_sort:0.8 rgb_split:0.7 jpeg_crush:0.75 -c 0.55
python glitch.py --list
```

### effects

- `interval_sort` - pixel sorting that stops at outlines/dark spots so colors melt locally instead of wiping the whole canvas
- `pixel_sort` - the original full-row `brightness > threshold` sort (tagged `ORIGINAL` in the gui)
- `rgb_split` - chromatic aberration plus random sideways rgb strip tears
- `scan_tear` - vhs horizontal slice offsets, ghost echoes, and frozen row smears
- `jpeg_crush` - encodes to a crusty jpeg in memory, pokes random scan bytes, and shifts raw rgb strips out of phase
- `block_corrupt` - random box teleports, channel swaps, xor, and bit-rotations
- `wave_warp` - sine wobble with sudden crt sync-loss jumps
- `acid_crush` - bayer dither grit, color crush, contrast punch, and highlight solarize
- `static_shred` - scanlines, sparse spikes, and sharp neon/black dropout streaks
- `core_preserve` - blends the original edges and high-pass detail back in so the subject survives all the chaos above
