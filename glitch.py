import argparse
import io
import os
import shutil
import numpy as np
from PIL import Image, ImageFilter, ImageOps

EFFECT_INFO = {
    'interval_sort': 'smart pixel sort that stops at edges instead of wiping the whole image',
    'pixel_sort':    'the original full-row brightness sort from the first script',
    'rgb_split':     'chromatic aberration + random sideways rgb strip tears',
    'scan_tear':     'vhs slice shifts, ghost double-exposures, and row smears',
    'jpeg_crush':    'in-memory jpeg byte corruption + raw rgb byte desync strips',
    'block_corrupt': 'random block teleports, bit-rotations, xor, and channel swaps',
    'wave_warp':     'sine wave wobble + sudden crt sync-loss jumps',
    'acid_crush':    'bayer dither grit, posterize crush, contrast burn, and highlight solarize',
    'static_shred':  'crt scanlines, sparse noise spikes, and neon/black dropout dashes',
}

EFFECT_DETAILS = {
    'interval_sort': (
        "smart interval pixel sort:\n"
        "1. grabs brightness and detects strong edges in the image\n"
        "2. splits each row into chunks between dark spots and outlines\n"
        "3. sorts pixels locally inside those chunks (by brightness, red, or R-B)\n"
        "4. at 0.40+ it also sorts random vertical columns for drip streaks\n\n"
        "higher strength = longer streaks and more bleed past weak edges"
    ),
    'pixel_sort': (
        "original full-row pixel sort:\n"
        "1. adds up R+G+B for every pixel (0 to 765)\n"
        "2. slider sets the threshold (~660 down to ~35; 0.98 is basically threshold=50)\n"
        "3. grabs every pixel above that threshold across the whole row, ignoring gaps\n"
        "4. sorts them by red channel and puts them back\n\n"
        "tip: pair with core preserve so the subject isn't completely erased"
    ),
    'rgb_split': (
        "rgb split / channel tear:\n"
        "1. pushes red up-right and blue down-left while green stays put\n"
        "2. grabs random horizontal strips and rolls 1 or 2 channels sideways\n"
        "3. at 0.35+ adds bright red/blue halo bleed around edges\n\n"
        "higher strength = wider rgb split and more torn bands"
    ),
    'scan_tear': (
        "vhs scan tear:\n"
        "1. cuts horizontal slices and shifts them sideways\n"
        "2. blends ~35% of shifted slices as semi-transparent ghosts\n"
        "3. smears single rows down into thin pause-bar streaks\n"
        "4. adds fast row-by-row horizontal jitter\n\n"
        "higher strength = more slices, wider jumps, and heavier jitter"
    ),
    'jpeg_crush': (
        "jpeg & byte databend:\n"
        "1. takes a few thin strips as raw rgb bytes and shifts them by 1-2 bytes (wrecks r/g/b alignment)\n"
        "2. compresses to a crusty low-quality jpeg in memory\n"
        "3. messes with random bytes inside the jpeg scan data (skipping 0xFF markers so it still opens)\n"
        "4. retries if the image collapsed flat, then blends the broken blocks back in\n\n"
        "higher strength = lower jpeg quality, more corrupted bytes, stronger blend"
    ),
    'block_corrupt': (
        "macroblock & bit shred:\n"
        "1. picks random rectangles across the image\n"
        "2. hits each box with a random corruption:\n"
        "   - copy from nearby offset\n"
        "   - bit-rotate a color channel for neon wrap colors\n"
        "   - swap rgb channels + maybe invert one\n"
        "   - xor a channel with a random byte\n"
        "   - freeze and repeat the top row down\n\n"
        "higher strength = way more broken blocks"
    ),
    'wave_warp': (
        "crt sync wave warp:\n"
        "1. builds a row-by-row horizontal wobble out of two sine waves\n"
        "2. throws in sudden step-function jumps on random bands\n"
        "3. shifts rows with clamped edges so borders don't wrap weirdly\n"
        "4. at 0.45+ adds a light vertical ripple across columns too\n\n"
        "higher strength = bigger waves and harder sync snaps"
    ),
    'acid_crush': (
        "bayer dither & acid crush:\n"
        "1. tiles a 4x4 bayer pattern and crushes colors down for gritty stipple texture\n"
        "2. boosts edge sharpness and pushes contrast hard\n"
        "3. at 0.50+ solarizes bright highlights (flips them to 255 - pixel)\n\n"
        "higher strength = fewer color levels, harsher contrast, lower solarize cutoff"
    ),
    'static_shred': (
        "scanlines & dropouts:\n"
        "1. darkens alternating scanlines scaled to image resolution\n"
        "2. sprinkles sparse noise spikes instead of foggy static everywhere\n"
        "3. drops sharp 1-2px white, black, cyan, red, magenta, or inverted dashes across rows\n\n"
        "higher strength = darker scanlines, more spikes, longer dropout streaks"
    ),
    'core_preserve': (
        "core subject preservation:\n"
        "1. extracts edges and high-pass detail from the clean image before glitching\n"
        "2. adds that high-pass detail back over the glitched colors so eyes/lines stay sharp\n"
        "3. blends structural outlines back toward the original while leaving flat areas wrecked\n"
        "4. protects dark ink/shadow lines so bright smears don't wash them out\n\n"
        "0.0 = pure chaos | ~0.55 = messed up but readable | 1.0 = locked outlines"
    ),
}

PRESETS = {
    'meltdown': {
        'core': 0.56,
        'effects': {
            'interval_sort': 0.75,
            'rgb_split':     0.65,
            'scan_tear':     0.55,
            'jpeg_crush':    0.72,
            'block_corrupt': 0.62,
            'wave_warp':     0.25,
            'acid_crush':    0.45,
            'static_shred':  0.40,
        },
    },
    'classic_raw': {
        'core': 0.58,
        'effects': {
            'pixel_sort':   0.95,
            'rgb_split':    0.45,
            'static_shred': 0.30,
        },
    },
    'vhs_hell': {
        'core': 0.55,
        'effects': {
            'wave_warp':    0.65,
            'scan_tear':    0.85,
            'rgb_split':    0.80,
            'static_shred': 0.75,
            'acid_crush':   0.40,
        },
    },
    'databend': {
        'core': 0.52,
        'effects': {
            'jpeg_crush':    0.85,
            'block_corrupt': 0.80,
            'rgb_split':     0.55,
            'scan_tear':     0.45,
            'static_shred':  0.35,
        },
    },
    'acid_sort': {
        'core': 0.62,
        'effects': {
            'interval_sort': 0.90,
            'acid_crush':    0.70,
            'rgb_split':     0.65,
            'block_corrupt': 0.35,
            'static_shred':  0.35,
        },
    },
    'ghost_core': {
        'core': 0.78,
        'effects': {
            'interval_sort': 0.85,
            'jpeg_crush':    0.80,
            'block_corrupt': 0.75,
            'scan_tear':     0.75,
            'rgb_split':     0.85,
            'wave_warp':     0.50,
            'acid_crush':    0.65,
            'static_shred':  0.60,
        },
    },
}


# --- core maps & restoring subject ---

def blur_arr(arr, radius):
    if radius <= 0.1:
        return arr.astype(np.float32)
    out = Image.fromarray(arr).filter(ImageFilter.GaussianBlur(radius=float(radius)))
    return np.asarray(out, dtype=np.float32)


def get_core(orig_rgb):
    # grab edges and fine detail from the unglitched image so we can re-anchor it later
    h, w, _ = orig_rgb.shape
    f = orig_rgb.astype(np.float32)

    dx = np.abs(np.diff(f, axis=1, prepend=f[:, :1]))
    dy = np.abs(np.diff(f, axis=0, prepend=f[:1, :]))
    grad = np.max(dx + dy, axis=2)

    scale = max(float(np.percentile(grad, 97)), 28.0)
    edge_norm = np.clip(grad / scale, 0.0, 1.0)

    # thicken edges slightly so thin lines don't get lost
    edge_img = Image.fromarray((edge_norm * 255.0).astype(np.uint8)).filter(ImageFilter.MaxFilter(size=3))
    edge_soft = np.asarray(
        edge_img.filter(ImageFilter.GaussianBlur(radius=max(0.8, min(h, w) * 0.0025))),
        dtype=np.float32,
    ) / 255.0
    edges = np.clip(np.maximum(edge_norm, edge_soft * 0.85), 0.0, 1.0)

    detail = f - blur_arr(orig_rgb, max(1.8, min(h, w) * 0.008))
    return edges, detail


def restore_core(orig_rgb, glitched_rgb, amount, edges, detail):
    s = float(np.clip(amount, 0.0, 1.0))
    if s <= 0.0:
        return glitched_rgb

    orig_f = orig_rgb.astype(np.float32)
    out = glitched_rgb.astype(np.float32)

    # push crisp high-pass detail into the glitched pixels first
    out = out + detail * (s * 0.85)

    # pull structural outlines back toward original while leaving flat spots messy
    tight = edges ** 1.2
    alpha = np.clip(s * (0.10 + 0.72 * tight), 0.0, 0.86)[:, :, None]
    out = out * (1.0 - alpha) + orig_f * alpha

    # keep dark ink / shadows from getting washed out by bright smears
    lum = 0.299 * orig_f[:, :, 0] + 0.587 * orig_f[:, :, 1] + 0.114 * orig_f[:, :, 2]
    dark = np.clip((90.0 - lum) / 90.0, 0.0, 1.0) * tight
    ink_a = np.clip(dark * s * 0.55, 0.0, 0.65)[:, :, None]
    out = out * (1.0 - ink_a) + np.minimum(out, orig_f) * ink_a

    return np.clip(out, 0, 255).astype(np.uint8)


# --- glitch effects ---

def _sort_spans(data, mask, rng, strength, max_span, prob):
    rows, cols, _ = data.shape
    lum = (
        0.299 * data[:, :, 0].astype(np.float32)
        + 0.587 * data[:, :, 1].astype(np.float32)
        + 0.114 * data[:, :, 2].astype(np.float32)
    )

    for r in range(rows):
        m = mask[r]
        if not np.any(m):
            continue

        padded = np.empty(cols + 2, dtype=bool)
        padded[0] = False
        padded[1:-1] = m
        padded[-1] = False
        diffs = np.diff(padded.astype(np.int8))
        starts = np.flatnonzero(diffs == 1)
        ends = np.flatnonzero(diffs == -1)

        row_px = data[r]
        row_lum = lum[r]
        mode = int(rng.integers(0, 5))
        rev = rng.random() < (0.22 + 0.18 * min(strength, 1.5))

        for s, e in zip(starts, ends):
            if e - s < 3 or rng.random() > prob:
                continue
            chunk_lim = max_span * (2 if rng.random() < 0.14 else 1)
            pos = int(s)
            while pos < e:
                end = min(int(e), pos + int(chunk_lim * rng.uniform(0.55, 1.15)))
                if end - pos >= 3:
                    span = row_px[pos:end]
                    if mode <= 2:
                        key = row_lum[pos:end]
                    elif mode == 3:
                        key = span[:, 0].astype(np.int16) - span[:, 2].astype(np.int16)
                    else:
                        key = span[:, 0]
                    order = np.argsort(key, kind='mergesort')
                    if rev:
                        order = order[::-1]
                    row_px[pos:end] = span[order]
                pos = end


def interval_sort(rgb, strength, rng, edges=None):
    out = rgb.copy()
    h, w, _ = out.shape
    lum = 0.299 * out[:, :, 0] + 0.587 * out[:, :, 1] + 0.114 * out[:, :, 2]

    low_t = max(10.0, 52.0 - 32.0 * strength)
    mask = (lum > low_t) & (lum < 256.0)

    if edges is not None:
        cut = max(0.20, 0.48 - 0.20 * strength)
        bleed = rng.random((h, w)) < (0.16 * min(strength, 1.5))
        mask &= (edges < cut) | bleed

    max_span = max(10, int(w * (0.14 + 0.36 * min(strength, 1.5))))
    _sort_spans(out, mask, rng, strength, max_span, min(0.96, 0.40 + 0.52 * strength))

    # drip some vertical columns too when strength is decent
    if strength >= 0.40:
        cols = rng.random(w) < min(0.45, 0.12 + 0.25 * strength)
        v_mask = mask[:, cols].T
        if np.any(v_mask):
            v_data = np.ascontiguousarray(out[:, cols].transpose(1, 0, 2))
            v_max = max(8, int(h * (0.08 + 0.20 * min(strength, 1.5))))
            _sort_spans(v_data, v_mask, rng, strength, v_max, min(0.85, 0.30 + 0.40 * strength))
            out[:, cols] = v_data.transpose(1, 0, 2)

    return out


def pixel_sort(rgb, strength, rng, edges=None):
    # original glitch.py sort: lower threshold = more of the image melts
    out = rgb.copy()
    threshold = int(np.clip(660.0 - 625.0 * min(strength, 1.05), 10.0, 760.0))
    brightness = np.sum(out.astype(np.int16), axis=2)
    mask = brightness > threshold

    for i in range(out.shape[0]):
        row_mask = mask[i]
        if np.any(row_mask):
            px = out[i, row_mask]
            out[i, row_mask] = px[px[:, 0].argsort(kind='mergesort')]

    return out


def _shift_clamp(arr, dx, dy):
    h, w = arr.shape[:2]
    ys = np.clip(np.arange(h) - dy, 0, h - 1)
    xs = np.clip(np.arange(w) - dx, 0, w - 1)
    return arr[ys[:, None], xs[None, :]]


def rgb_split(rgb, strength, rng, edges=None):
    h, w, _ = rgb.shape
    out = rgb.copy()

    dx = max(2, int(w * 0.018 * strength))
    dy = max(1, int(h * 0.008 * strength))
    out[:, :, 0] = _shift_clamp(rgb[:, :, 0], dx, -dy)
    out[:, :, 2] = _shift_clamp(rgb[:, :, 2], -dx, dy)

    # rip random horizontal bands sideways in 1-2 channels
    max_tear = max(6, int(w * 0.09 * strength))
    max_bh = max(3, int(h * 0.045))
    for _ in range(int(5 + 24 * strength)):
        bh = int(rng.integers(2, max_bh + 1))
        y0 = int(rng.integers(0, max(1, h - bh)))
        shift = int(rng.integers(-max_tear, max_tear + 1))
        if shift == 0:
            continue
        ch = int(rng.integers(0, 3))
        out[y0:y0 + bh, :, ch] = np.roll(out[y0:y0 + bh, :, ch], shift, axis=1)
        if rng.random() < 0.35:
            ch2 = (ch + int(rng.integers(1, 3))) % 3
            out[y0:y0 + bh, :, ch2] = np.roll(out[y0:y0 + bh, :, ch2], -shift // 2, axis=1)

    if strength >= 0.35:
        halo = min(0.45, 0.25 * strength)
        echo = out.astype(np.float32)
        echo[:, :, 0] = np.maximum(echo[:, :, 0], _shift_clamp(rgb[:, :, 0], dx * 2, 0).astype(np.float32))
        echo[:, :, 2] = np.maximum(echo[:, :, 2], _shift_clamp(rgb[:, :, 2], -dx * 2, 0).astype(np.float32))
        out = np.clip(out.astype(np.float32) * (1.0 - halo) + echo * halo, 0, 255).astype(np.uint8)

    return out


def scan_tear(rgb, strength, rng, edges=None):
    h, w, _ = rgb.shape
    out = rgb.copy()

    max_off = max(6, int(w * 0.14 * strength))
    max_sh = max(3, int(h * 0.045))
    for _ in range(int(8 + 28 * strength)):
        sh = int(rng.integers(1, max_sh + 1))
        y0 = int(rng.integers(0, max(1, h - sh)))
        off = int(rng.integers(-max_off, max_off + 1))
        if off == 0:
            continue
        shifted = np.roll(out[y0:y0 + sh], off, axis=1)
        if rng.random() < 0.35:
            a = float(rng.uniform(0.45, 0.75))
            out[y0:y0 + sh] = (out[y0:y0 + sh].astype(np.float32) * (1 - a) + shifted.astype(np.float32) * a).astype(np.uint8)
        else:
            out[y0:y0 + sh] = shifted

    # vhs row-freeze smears
    max_smear = max(4, int(h * 0.03))
    for _ in range(int(2 + 12 * strength)):
        sh = int(rng.integers(2, max_smear + 1))
        y0 = int(rng.integers(0, max(1, h - sh)))
        a = float(rng.uniform(0.40, 0.80))
        out[y0:y0 + sh] = (out[y0:y0 + sh].astype(np.float32) * (1 - a) + out[y0:y0 + 1].astype(np.float32) * a).astype(np.uint8)

    # single-row jitter
    jit_rows = np.flatnonzero(rng.random(h) < min(0.35, 0.08 + 0.22 * strength))
    jit_amp = max(2, int(w * 0.015 * strength))
    for r, off in zip(jit_rows, rng.integers(-jit_amp, jit_amp + 1, size=len(jit_rows))):
        if off != 0:
            out[r] = np.roll(out[r], int(off), axis=0)

    return out


def jpeg_crush(rgb, strength, rng, edges=None):
    h, w, _ = rgb.shape
    out = rgb.copy()

    # shift raw rgb bytes on a few thin strips so channels go out of phase
    max_dh = max(2, int(h * 0.025))
    for _ in range(int(2 + 10 * strength)):
        dh = int(rng.integers(1, max_dh + 1))
        y0 = int(rng.integers(0, max(1, h - dh)))
        raw = np.frombuffer(out[y0:y0 + dh].tobytes(), dtype=np.uint8)
        shift = int(rng.choice([1, 2, 4, 5, 7, -1, -2])) + int(rng.integers(-12, 13)) * 3
        out[y0:y0 + dh] = np.roll(raw, shift).reshape(dh, w, 3)

    # encode to jpeg in memory and poke the scan bytes
    q = int(np.clip(52 - 44 * strength, 4, 65))
    buf = io.BytesIO()
    Image.fromarray(out).save(buf, format='JPEG', quality=q, subsampling=2)
    raw_jpg = buf.getvalue()

    sos = raw_jpg.find(b'\xff\xda')
    if sos != -1 and sos + 4 < len(raw_jpg):
        hdr_len = (raw_jpg[sos + 2] << 8) | raw_jpg[sos + 3]
        start = sos + 2 + hdr_len
        end = len(raw_jpg) - 2
        span = end - start

        if span > 64:
            edits = max(1, int(1 + 5 * strength))
            decoded = None
            for _ in range(8):
                mut = bytearray(raw_jpg)
                lo = start + int(span * 0.12)
                hi = start + int(span * 0.85)
                if hi <= lo:
                    continue
                for _ in range(edits):
                    pos = int(rng.integers(lo, hi))
                    # don't touch or insert 0xFF or jpeg stops decoding right there
                    if mut[pos] == 0xFF or mut[pos - 1] == 0xFF:
                        continue
                    val = int(rng.integers(0, 255))
                    mut[pos] = 0xFE if val == 0xFF else val
                try:
                    im = Image.open(io.BytesIO(bytes(mut)))
                    im.load()
                    arr = np.asarray(im.convert('RGB'), dtype=np.uint8)
                    # skip edits that turned the bottom half into flat gray
                    if arr.shape == (h, w, 3) and float(np.std(arr[h // 2:])) > 14.0:
                        decoded = arr
                        break
                except Exception:
                    continue

            if decoded is not None:
                blend = min(0.92, 0.55 + 0.35 * strength)
                out = np.clip(out.astype(np.float32) * (1 - blend) + decoded.astype(np.float32) * blend, 0, 255).astype(np.uint8)
            else:
                out = np.asarray(Image.open(io.BytesIO(raw_jpg)).convert('RGB'), dtype=np.uint8)

    return out


def block_corrupt(rgb, strength, rng, edges=None):
    h, w, _ = rgb.shape
    out = rgb.copy()
    src = rgb.copy()

    min_bw, max_bw = max(6, int(w * 0.02)), max(10, int(w * 0.22))
    min_bh, max_bh = max(3, int(h * 0.01)), max(7, int(h * 0.09))

    for _ in range(int(10 + 48 * strength)):
        bw = int(rng.integers(min_bw, max_bw + 1))
        bh = int(rng.integers(min_bh, max_bh + 1))
        x0 = int(rng.integers(0, max(1, w - bw)))
        y0 = int(rng.integers(0, max(1, h - bh)))

        mode = int(rng.integers(0, 5))
        if mode == 0:
            sx = int(np.clip(x0 + int(rng.integers(-max(8, w // 8), max(9, w // 8))), 0, max(0, w - bw)))
            sy = int(np.clip(y0 + int(rng.integers(-max(6, h // 10), max(7, h // 10))), 0, max(0, h - bh)))
            out[y0:y0 + bh, x0:x0 + bw] = src[sy:sy + bh, sx:sx + bw]
        elif mode == 1:
            blk = out[y0:y0 + bh, x0:x0 + bw].copy()
            sh = int(rng.integers(1, 4))
            ch = int(rng.integers(0, 3))
            c = blk[:, :, ch]
            blk[:, :, ch] = ((c << sh) | (c >> (8 - sh))) & 0xFF
            out[y0:y0 + bh, x0:x0 + bw] = blk
        elif mode == 2:
            blk = out[y0:y0 + bh, x0:x0 + bw][:, :, rng.permutation(3)].copy()
            if rng.random() < 0.45:
                c = int(rng.integers(0, 3))
                blk[:, :, c] = 255 - blk[:, :, c]
            out[y0:y0 + bh, x0:x0 + bw] = blk
        elif mode == 3:
            ch = int(rng.integers(0, 3))
            out[y0:y0 + bh, x0:x0 + bw, ch] ^= int(rng.integers(0x18, 0x7F))
        else:
            out[y0:y0 + bh, x0:x0 + bw] = np.repeat(out[y0:y0 + 1, x0:x0 + bw], bh, axis=0)

    return out


def wave_warp(rgb, strength, rng, edges=None):
    h, w, _ = rgb.shape
    ys = np.arange(h, dtype=np.float32)

    dx = (
        (w * 0.032 * strength) * np.sin(ys * float(rng.uniform(1.5, 4.5)) * 2 * np.pi / max(h, 1) + float(rng.uniform(0, 6.28)))
        + (w * 0.014 * strength) * np.sin(ys * float(rng.uniform(8.0, 22.0)) * 2 * np.pi / max(h, 1) + float(rng.uniform(0, 6.28)))
    )

    for _ in range(int(2 + 8 * strength)):
        sy = int(rng.integers(0, h))
        sh = int(rng.integers(3, max(6, h // 16)))
        dx[sy:min(h, sy + sh)] += float(rng.uniform(-1.0, 1.0)) * w * 0.045 * strength

    xs = np.clip(np.arange(w, dtype=np.int32)[None, :] - np.rint(dx).astype(np.int32)[:, None], 0, w - 1)
    out = rgb[np.arange(h)[:, None], xs]

    if strength >= 0.45:
        v_amp = h * 0.012 * (strength - 0.3)
        dy = np.rint(v_amp * np.sin(np.arange(w, dtype=np.float32) * float(rng.uniform(2.0, 7.0)) * 2 * np.pi / max(w, 1) + float(rng.uniform(0, 6.28)))).astype(np.int32)[None, :]
        out = out[np.clip(np.arange(h)[:, None] - dy, 0, h - 1), np.arange(w)[None, :]]

    return out


def acid_crush(rgb, strength, rng, edges=None):
    h, w, _ = rgb.shape
    f = rgb.astype(np.float32)

    bayer = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], dtype=np.float32) / 16.0 - 0.5
    tile = np.tile(bayer, (h // 4 + 1, w // 4 + 1))[:h, :w, None]

    step = 255.0 / max(3.0, 18.0 - 13.0 * min(strength, 1.2))
    dithered = np.clip(np.round((f + tile * step * 0.95) / step) * step, 0.0, 255.0)

    blur = blur_arr(rgb, max(1.0, min(h, w) * 0.004))
    sharp = np.clip(dithered + (f - blur) * (0.65 * strength), 0.0, 255.0)
    contrasted = np.clip((sharp - 127.5) * (1.0 + 0.55 * min(strength, 1.3)) + 127.5, 0.0, 255.0)

    if strength >= 0.50:
        t = max(165.0, 235.0 - 55.0 * (strength - 0.5))
        solar = np.where(contrasted > t, 255.0 - contrasted, contrasted)
        m = min(0.55, 0.35 * strength)
        contrasted = contrasted * (1.0 - m) + solar * m

    mix = min(0.90, 0.35 + 0.55 * strength)
    return np.clip(f * (1.0 - mix) + contrasted * mix, 0, 255).astype(np.uint8)


def static_shred(rgb, strength, rng, edges=None):
    h, w, _ = rgb.shape
    f = rgb.astype(np.float32)

    period = max(2, int(round(max(h, w) / 280.0)))
    ys = np.arange(h)[:, None, None]
    f *= 1.0 - min(0.24, 0.16 * strength) * ((ys // period) % 2 == 1)

    spikes = rng.random((h, w)) < min(0.18, 0.02 + 0.10 * strength)
    if np.any(spikes):
        noise = rng.normal(0.0, 42.0 * strength, size=(h, w, 3)).astype(np.float32)
        f[spikes] += noise[spikes]

    out = np.clip(f, 0, 255).astype(np.uint8)

    colors = np.array([[255, 255, 255], [0, 0, 0], [255, 30, 60], [0, 255, 230], [255, 0, 210]], dtype=np.uint8)
    max_len = max(8, int(w * (0.06 + 0.18 * strength)))
    for _ in range(int(10 + 55 * strength)):
        y = int(rng.integers(0, h))
        x = int(rng.integers(0, w))
        y2 = min(h, y + (1 if rng.random() < 0.80 else 2))
        x2 = min(w, x + int(rng.integers(4, max_len + 1)))
        if rng.random() < 0.30:
            out[y:y2, x:x2] = 255 - out[y:y2, x:x2]
        else:
            out[y:y2, x:x2] = colors[int(rng.integers(0, len(colors)))]

    return out


EFFECT_FUNCS = {
    'interval_sort': interval_sort,
    'pixel_sort':    pixel_sort,
    'rgb_split':     rgb_split,
    'scan_tear':     scan_tear,
    'jpeg_crush':    jpeg_crush,
    'block_corrupt': block_corrupt,
    'wave_warp':     wave_warp,
    'acid_crush':    acid_crush,
    'static_shred':  static_shred,
}


# --- pipeline & saving ---

def load_image(path, max_size=None):
    try:
        img = ImageOps.exif_transpose(Image.open(path))
    except Exception as e:
        raise RuntimeError(f"couldn't open '{path}': {e}") from e

    if max_size and max(img.size) > max_size:
        img = img.copy()
        img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)

    arr = np.asarray(img.convert('RGBA'), dtype=np.uint8)
    rgb = arr[:, :, :3].copy()
    alpha = arr[:, :, 3].copy()
    edges, detail = get_core(rgb)

    return {
        'rgb': rgb,
        'alpha': alpha,
        'has_alpha': bool(np.any(alpha < 255)),
        'edges': edges,
        'detail': detail,
    }


def run_glitch(src, effects=None, core=0.56, seed=None):
    if effects is None:
        effects = PRESETS['meltdown']['effects']

    rng = np.random.default_rng(seed)
    work = src['rgb'].copy()
    used = []

    for name, val in effects.items():
        s = float(val)
        if s <= 0.0:
            continue
        if name not in EFFECT_FUNCS:
            raise ValueError(f"unknown effect '{name}'. options: {', '.join(EFFECT_FUNCS)}")
        work = EFFECT_FUNCS[name](work, s, rng, edges=src['edges'])
        used.append(f"{name}={s:.2f}")

    work = restore_core(src['rgb'], work, core, src['edges'], src['detail'])

    if src['has_alpha']:
        img = Image.fromarray(np.dstack([work, src['alpha']]), mode='RGBA')
    else:
        img = Image.fromarray(work, mode='RGB')

    return img, used


def archive_old(out_path, folder='outputs'):
    # move old output to outputs/old0.png, old1.png, ... instead of replacing it
    if not os.path.exists(out_path):
        return None
    os.makedirs(folder, exist_ok=True)
    ext = os.path.splitext(out_path)[1] or '.png'
    i = 0
    while True:
        dest = os.path.join(folder, f'old{i}{ext}')
        if not os.path.exists(dest):
            break
        i += 1
    shutil.move(out_path, dest)
    print(f"moved old '{out_path}' -> '{dest}'")
    return dest


def glitch_file(in_path, out_path='glitched_output.png', effects=None, core=0.56, out_dir='outputs', seed=None):
    src = load_image(in_path)
    img, used = run_glitch(src, effects=effects, core=core, seed=seed)

    parent = os.path.dirname(out_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    archive_old(out_path, folder=out_dir)

    # jpeg/bmp hate RGBA
    if os.path.splitext(out_path)[1].lower() in ('.jpg', '.jpeg', '.bmp') and img.mode == 'RGBA':
        img = img.convert('RGB')

    img.save(out_path)
    print(f"done! [{', '.join(used) or 'none'} | core={core:.2f}] -> '{out_path}'")
    return out_path


# --- cli & interactive menu ---

def _parse_val(raw, default=0.65):
    txt = raw.strip().rstrip('%')
    if not txt:
        return default
    v = float(txt)
    if v > 2.0:
        v /= 100.0
    return max(0.0, min(2.0, v))


def interactive_pick(def_in, def_out, def_dir, def_core):
    print("\n--- glitch interactive ---")
    imgs = sorted(f for f in os.listdir('.') if os.path.isfile(f) and os.path.splitext(f)[1].lower() in ('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.jfif'))
    if imgs:
        print("images here:", ", ".join(imgs[:12]) + (" ..." if len(imgs) > 12 else ""))
    in_path = input(f"input image [{def_in}]: ").strip() or def_in

    print("\npresets:")
    pnames = list(PRESETS.keys())
    for i, p in enumerate(pnames, 1):
        print(f"  P{i}. {p:<11} -> {', '.join(f'{k}:{v}' for k, v in PRESETS[p]['effects'].items())} (core:{PRESETS[p]['core']})")

    print("\neffects:")
    enames = list(EFFECT_INFO.keys())
    for i, e in enumerate(enames, 1):
        print(f"  {i}. {e:<14} - {EFFECT_INFO[e]}")

    pick = input("\npick preset (like P1) or effect numbers (like 1,3,5) [P1]: ").strip() or 'P1'
    selected = {}
    core = def_core

    if pick.upper().startswith('P') and pick[1:].isdigit() and 1 <= int(pick[1:]) <= len(pnames):
        p = pnames[int(pick[1:]) - 1]
        selected = dict(PRESETS[p]['effects'])
        core = PRESETS[p]['core']
    elif pick.lower() in PRESETS:
        p = pick.lower()
        selected = dict(PRESETS[p]['effects'])
        core = PRESETS[p]['core']
    else:
        tokens = [t.strip() for t in pick.replace(' ', ',').split(',') if t.strip()]
        chosen = []
        for t in tokens:
            if t.isdigit() and 1 <= int(t) <= len(enames):
                chosen.append(enames[int(t) - 1])
            elif t in EFFECT_FUNCS:
                chosen.append(t)
        if not chosen:
            print("didn't catch any valid effects, using meltdown")
            selected = dict(PRESETS['meltdown']['effects'])
        else:
            print("\nstrength for each (0.0 to 1.0, or 1-100%, enter = 0.65):")
            for name in chosen:
                selected[name] = _parse_val(input(f"  {name} [0.65]: "), 0.65)

    core = min(1.0, _parse_val(input(f"\ncore preserve (0.0=chaos, 1.0=clearer subject) [{core}]: "), core))
    raw_seed = input("seed (blank = random): ").strip()
    seed = int(raw_seed) if raw_seed.lstrip('-').isdigit() else None

    print(f"\nconfig if you want to save it:\n  CORE_PRESERVE = {core}\n  SELECTED_EFFECTS = {selected}\n")
    glitch_file(in_path, def_out, effects=selected, core=core, out_dir=def_dir, seed=seed)


def print_list():
    print("effects:")
    for k, desc in EFFECT_INFO.items():
        print(f"  {k:<15} {desc}")
    print("\npresets:")
    for p, cfg in PRESETS.items():
        print(f"  {p:<12} core={cfg['core']} | {', '.join(f'{k}:{v}' for k, v in cfg['effects'].items())}")


# --- CONFIGURATION ---

INPUT_IMAGE = 'baba.png'
OUTPUT_IMAGE = 'glitched_output.png'
ARCHIVE_DIR = 'outputs'

INTERACTIVE_MODE = False  # set True if you want terminal prompts every run
SEED = None               # put a number (e.g. 42) if you want the exact same glitch twice

# higher = easier to tell what the image actually is (0.0 - 1.0)
CORE_PRESERVE = 0.56

# set any effect to 0.0 to turn it off, or push past 1.0 (up to 1.5) if you want
SELECTED_EFFECTS = {
    'interval_sort': 0.75,
    'pixel_sort':    0.0,   # original full-row sort (0.98 ~= threshold 50)
    'rgb_split':     0.65,
    'scan_tear':     0.55,
    'jpeg_crush':    0.72,
    'block_corrupt': 0.62,
    'wave_warp':     0.25,
    'acid_crush':    0.45,
    'static_shred':  0.40,
}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='mess up images while keeping the subject recognizable')
    parser.add_argument('input', nargs='?', help=f'input image (default: {INPUT_IMAGE})')
    parser.add_argument('-o', '--output', default=OUTPUT_IMAGE, help=f'output file (default: {OUTPUT_IMAGE})')
    parser.add_argument('-g', '--gui', action='store_true', help='open the slider gui')
    parser.add_argument('-i', '--interactive', action='store_true', help='pick effects in terminal')
    parser.add_argument('-p', '--preset', choices=list(PRESETS.keys()), help='use a preset')
    parser.add_argument('-e', '--effects', nargs='+', help='effects like interval_sort:0.8 rgb_split:0.7')
    parser.add_argument('-c', '--core', type=float, default=None, help='core preserve (0.0 - 1.0)')
    parser.add_argument('-s', '--seed', type=int, default=SEED, help='random seed')
    parser.add_argument('--list', action='store_true', help='show all effects and presets')
    args = parser.parse_args()

    if args.list:
        print_list()
    elif args.gui:
        from glitch_gui import launch_gui
        launch_gui(initial_input=args.input or INPUT_IMAGE)
    elif args.interactive or (INTERACTIVE_MODE and not args.effects and not args.preset):
        interactive_pick(args.input or INPUT_IMAGE, args.output, ARCHIVE_DIR, args.core if args.core is not None else CORE_PRESERVE)
    else:
        eff = dict(SELECTED_EFFECTS)
        core = CORE_PRESERVE
        if args.preset:
            eff = dict(PRESETS[args.preset]['effects'])
            core = PRESETS[args.preset]['core']
        if args.effects:
            eff = {}
            for item in args.effects:
                if ':' in item:
                    k, v = item.split(':', 1)
                    eff[k.strip()] = _parse_val(v, 0.65)
                else:
                    eff[item.strip()] = 0.65
        if args.core is not None:
            core = float(np.clip(args.core, 0.0, 1.0))

        glitch_file(args.input or INPUT_IMAGE, args.output, effects=eff, core=core, out_dir=ARCHIVE_DIR, seed=args.seed)
