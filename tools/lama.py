"""Fill the masked parts of a picture with the LaMa inpainting model (ONNX, CPU).

    lama.py MODEL IN.png MASK.png OUT.png

Run with a Python that has onnxruntime, numpy and opencv (see docs/TECHNICAL.md: the
build calls it for the newspaper map). The picture is filled in tiles of the model's
own size (512), each tile enlarged first by `scale` so that thin printed lines are a few
pixels wide where the model sees them; only the masked pixels change."""
import sys

import cv2
import numpy as np
import onnxruntime as ort

SIZE = 512


def run(sess, img, mask):
    """img: HxWx3 uint8 BGR, mask: HxW bool, both at most SIZE square."""
    h, w = mask.shape
    pi = np.zeros((SIZE, SIZE, 3), np.uint8)
    pm = np.zeros((SIZE, SIZE), np.float32)
    pi[:h, :w] = img
    # pad by reflection, so the model sees paper rather than black beyond the edge
    if h < SIZE or w < SIZE:
        pi = cv2.copyMakeBorder(img, 0, SIZE - h, 0, SIZE - w, cv2.BORDER_REFLECT)
    pm[:h, :w] = mask
    x = cv2.cvtColor(pi, cv2.COLOR_BGR2RGB).astype(np.float32).transpose(2, 0, 1)[None] / 255.0
    m = pm[None, None]
    out = sess.run(None, {'image': x, 'mask': m})[0][0].transpose(1, 2, 0)
    if out.max() <= 1.5:
        out = out * 255.0
    out = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_RGB2BGR)
    return out[:h, :w]


def inpaint(sess, img, mask, scale=2.0, overlap=96):
    H, W = mask.shape
    big = cv2.resize(img, (int(round(W * scale)), int(round(H * scale))), interpolation=cv2.INTER_CUBIC)
    bm = cv2.resize(mask.astype(np.uint8), (big.shape[1], big.shape[0]), interpolation=cv2.INTER_NEAREST) > 0
    res = big.astype(np.float32)
    acc = np.zeros(big.shape[:2], np.float32)
    out = np.zeros_like(res)
    step = SIZE - overlap
    bh, bw = bm.shape
    ys = list(range(0, max(bh - SIZE, 0) + 1, step))
    xs = list(range(0, max(bw - SIZE, 0) + 1, step))
    if ys[-1] + SIZE < bh:
        ys.append(bh - SIZE)
    if xs[-1] + SIZE < bw:
        xs.append(bw - SIZE)
    # tiles blended with a soft window so their seams do not show
    win1 = lambda n: np.minimum(np.minimum(np.arange(n) + 1, n - np.arange(n)) / (overlap / 2), 1.0)
    for y in ys:
        for x in xs:
            tm = bm[y:y + SIZE, x:x + SIZE]
            if not tm.any():
                continue
            t = run(sess, big[y:y + SIZE, x:x + SIZE], tm).astype(np.float32)
            wy, wx = win1(t.shape[0]), win1(t.shape[1])
            wgt = np.outer(wy, wx).astype(np.float32)
            out[y:y + SIZE, x:x + SIZE] += t * wgt[..., None]
            acc[y:y + SIZE, x:x + SIZE] += wgt
    fill = np.where(acc[..., None] > 0, out / np.maximum(acc, 1e-6)[..., None], res)
    small = cv2.resize(fill, (W, H), interpolation=cv2.INTER_AREA)
    res = img.astype(np.float32).copy()
    res[mask] = small[mask]
    return np.clip(res, 0, 255).astype(np.uint8)


def main():
    model, src, msk, dst = sys.argv[1:5]
    scale = float(sys.argv[5]) if len(sys.argv) > 5 else 2.0
    so = ort.SessionOptions()
    so.intra_op_num_threads = 2  # keep the machine's load low
    sess = ort.InferenceSession(model, so, providers=['CPUExecutionProvider'])
    img = cv2.imread(src, cv2.IMREAD_COLOR)
    mask = cv2.imread(msk, cv2.IMREAD_GRAYSCALE) > 127
    cv2.imwrite(dst, inpaint(sess, img, mask, scale))


if __name__ == '__main__':
    main()
