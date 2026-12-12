# Feature functions extracted from the hash-verified source.
# Source SHA256: ded91a3dfac0a3b08279d626f2d55e873540c5bc43e6eb8104f38a6983af5288
import math
def check(condition, message):
    if not condition:
        raise RuntimeError(message)

def features(image):
    """Object shape features computed only from RGB image pixels, with no label or geometry input.

    The red mask locates the foreground.  Classification is learned by SVM; there
    is no hand-coded cube/cylinder decision rule.  Both object classes use red.
    """
    import numpy as np
    from PIL import Image
    if not isinstance(image, Image.Image):
        image = Image.fromarray(np.asarray(image, dtype=np.uint8))
    image = image.convert('RGB')
    w, h = image.size
    check(min(w, h) >= 128, 'Image too small')
    rgb = np.asarray(image, dtype=np.float32)
    r, g, bl = (rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2])
    mask = (r > 70) & (r > 1.3 * g) & (r > 1.18 * bl) & (r - g > 30)
    yy, xx = np.nonzero(mask)
    check(len(xx) >= 100, 'Red object segmentation failed; no valid image-only inference')
    x0, x1 = (int(xx.min()), int(xx.max() + 1))
    y0, y1 = (int(yy.min()), int(yy.max() + 1))
    bw, bh = (x1 - x0, y1 - y0)
    side = max(16, int(math.ceil(max(bw, bh) * 1.3)))
    cx = (x0 + x1) / 2
    cy = (y0 + y1) / 2
    left = int(round(cx - side / 2))
    top = int(round(cy - side / 2))
    bounds = (left, top, left + side, top + side)
    mask_image = Image.fromarray(np.uint8(mask) * 255, mode='L')
    local = np.asarray(mask_image.crop(bounds).resize((48, 48), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    red_img = Image.fromarray(np.uint8(np.clip(rgb[:, :, 0], 0, 255)), mode='L')
    red_local = np.asarray(red_img.crop(bounds).resize((32, 32), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    shape32 = np.asarray(mask_image.crop(bounds).resize((32, 32), Image.Resampling.BILINEAR), dtype=np.float32) / 255.0
    shading32 = (red_local * shape32).reshape(16, 2, 16, 2).mean(axis=(1, 3))
    gx = np.zeros_like(local)
    gy = np.zeros_like(local)
    gx[:, 1:-1] = local[:, 2:] - local[:, :-2]
    gy[1:-1, :] = local[2:, :] - local[:-2, :]
    mag = np.sqrt(gx * gx + gy * gy)
    angle = np.mod(np.arctan2(gy, gx), np.pi)
    bins = np.minimum(8, np.floor(angle * (9 / np.pi)).astype(np.int32))
    hist = np.zeros((6, 6, 9), dtype=np.float32)
    for row in range(6):
        for col in range(6):
            sub_bins = bins[row * 8:(row + 1) * 8, col * 8:(col + 1) * 8].reshape(-1)
            sub_mag = mag[row * 8:(row + 1) * 8, col * 8:(col + 1) * 8].reshape(-1)
            h9 = np.bincount(sub_bins, weights=sub_mag, minlength=9).astype(np.float32)
            hist[row, col] = h9 / (float(np.linalg.norm(h9)) + 1e-05)
    profiles = np.r_[shape32.mean(axis=0), shape32.mean(axis=1)].astype(np.float32)
    geom = np.asarray((float(bw / bh), float(mask.sum() / (bw * bh)), float(bw / w), float(bh / h)), dtype=np.float32)
    vector = np.concatenate((hist.reshape(-1), shape32.reshape(-1), shading32.reshape(-1), profiles, geom)).astype(np.float32)
    check(vector.shape == (1672,) and bool(np.isfinite(vector).all()), 'Feature vector invalid')
    return vector
