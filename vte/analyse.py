"""Work out which pixels belong to a text, what is behind it, and its style."""
from __future__ import annotations

import base64
from typing import List, Optional, Tuple

import cv2
import numpy as np


def rotated_rect(cx, cy, w, h, angle) -> np.ndarray:
    return cv2.boxPoints(((float(cx), float(cy)), (max(float(w), 1), max(float(h), 1)), float(angle)))


def region_for(cx, cy, w, h, angle, pad) -> Tuple[int, int, int, int]:
    q = rotated_rect(cx, cy, w + 2 * pad, h + 2 * pad, angle)
    x0, y0 = np.floor(q.min(axis=0)).astype(int)
    x1, y1 = np.ceil(q.max(axis=0)).astype(int)
    return int(x0), int(y0), int(x1 - x0), int(y1 - y0)


def cut(img: np.ndarray, x: int, y: int, w: int, h: int) -> np.ndarray:
    """Crop that may extend past the edges, which are repeated."""
    H, W = img.shape[:2]
    xs = np.clip(np.arange(x, x + w), 0, W - 1)
    ys = np.clip(np.arange(y, y + h), 0, H - 1)
    return img[ys][:, xs]


def polygon(shape, cx, cy, w, h, angle) -> np.ndarray:
    m = np.zeros(shape[:2], np.uint8)
    cv2.fillConvexPoly(m, np.round(rotated_rect(cx, cy, w, h, angle)).astype(np.int32), 255)
    return m


def _drop_background(m: np.ndarray, poly: np.ndarray, border: np.ndarray, height: float) -> np.ndarray:
    """Remove the parts that run into the border of the box: letters stay inside it."""
    m = (m & (poly > 0)).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=4)
    if n <= 1:
        return m > 0
    touch = np.bincount(lab[border], minlength=n)
    keep = (touch <= 0.35 * height) & (stats[:, cv2.CC_STAT_AREA] >= 3)
    keep[0] = False
    return keep[lab]


def _candidates(lab: np.ndarray, inside: np.ndarray, usable: np.ndarray):
    """Ways of splitting the box into letters and the rest."""
    zone = inside & usable
    if zone.sum() < 40:
        zone = inside
    for c in range(3):
        v = lab[:, :, c][zone]
        if v.std() < 2:
            continue
        thr, _ = cv2.threshold(v.reshape(-1, 1), 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        hi = lab[:, :, c] > thr
        yield hi & zone
        yield ~hi & zone
    px = lab[zone].astype(np.float32)
    some = px[np.linspace(0, len(px) - 1, min(len(px), 3000)).astype(int)]
    cv2.setRNGSeed(1)
    for k in (3, 4):
        if len(some) < k * 10:
            continue
        _, _, centers = cv2.kmeans(some, k, None, (3, 15, 1.0), 2, cv2.KMEANS_PP_CENTERS)
        near = np.argmin(((lab[:, :, None].astype(np.float32) - centers) ** 2).sum(3), axis=2)
        for i in range(k):
            yield (near == i) & zone


def _width(m: np.ndarray) -> float:
    return float(m.any(axis=0).sum())


def _quality(m: np.ndarray, lab: np.ndarray, inside: np.ndarray, columns: float, height: float) -> float:
    """How much a candidate looks like writing: one colour, unlike its surroundings, all along the box."""
    n = int(m.sum())
    if n < 12 or n > 0.7 * inside.sum():
        return 0.0
    f = lab.astype(np.float32)
    core = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0
    color = np.median(f[core if core.sum() > 20 else m], axis=0)
    even = np.median(np.linalg.norm(f[m] - color, axis=1))
    around = (grow(m.astype(np.uint8), 2) > 0) & ~(grow(m.astype(np.uint8), 1) > 0)
    if not around.any():
        return 0.0
    contrast = np.percentile(np.linalg.norm(f[around] - color, axis=1), 25)
    rows = np.nonzero(m.any(axis=1))[0]
    tall = min(1.0, (rows[-1] - rows[0] + 1) / (0.5 * height))
    return min(contrast, 60) / 60 * (1 / (1 + even / 12)) * min(1.0, _width(m) / (0.6 * columns)) * tall


def _filled(m: np.ndarray) -> np.ndarray:
    """The shape with its holes filled in."""
    pad = cv2.copyMakeBorder(m.astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    n, lab, _, _ = cv2.connectedComponentsWithStats(1 - pad, connectivity=4)
    return (lab != lab[0, 0])[1:-1, 1:-1]


def glyphs(crops: List[np.ndarray], poly: np.ndarray, height: float, still: bool) -> np.ndarray:
    """Boolean mask of the letters themselves (without outline), from several sightings."""
    inside = poly > 0
    border = inside & (cv2.erode(poly, np.ones((3, 3), np.uint8), borderType=cv2.BORDER_CONSTANT,
                                 borderValue=0) == 0)
    stack = np.stack(crops).astype(np.float32)
    mid = np.median(stack, axis=0)
    usable = np.ones(inside.shape, bool)
    if still and len(crops) >= 3:   # what changes from one sighting to the next is background
        change = np.median(np.abs(stack - mid), axis=0).max(axis=2)
        usable = change < 14
    lab = cv2.cvtColor(np.clip(mid, 0, 255).astype(np.uint8), cv2.COLOR_BGR2LAB)
    columns = max(1.0, inside.any(axis=0).sum() - 0.2 * height)
    found = []
    for m in _candidates(lab, inside, usable):
        m = _drop_background(m, poly, border, height)
        q = _quality(m, lab, inside, columns, height)
        if q > 0:
            found.append((q, m))
    if not found:
        return inside.copy() if inside.any() else np.ones_like(inside)
    top, best = max(found, key=lambda f: f[0])
    # An outline can look like writing too. If what it encloses runs all along it, that is the text.
    # The holes of ordinary letters (a, e, o) cover much less of the line.
    shell = _filled(best) & ~best
    if _width(shell) > 0.6 * _width(best) and shell.sum() > 0.35 * best.sum():
        px = lab[shell].astype(np.float32)
        color = np.median(px, axis=0)
        body = shell & (np.linalg.norm(lab.astype(np.float32) - color, axis=2) < 45)
        if body.sum() > 0.55 * shell.sum() and _width(body) > 0.55 * _width(best):
            best = body
    fuller = _along(lab, best, inside)
    if fuller is not None:
        toward, axis = fuller
        strong = inside & (toward > 1.3) & axis
        # Only the soft rim of the letters was picked: move on to their full colour.
        if strong.sum() > 0.2 * best.sum() and _width(strong) > 0.45 * _width(best):
            whole = _drop_background(inside & axis & (toward > 0.5 * np.median(toward[strong])), poly, border, height)
            if _width(whole) > 0.7 * _width(best):
                best = whole
    return best


def _along(lab: np.ndarray, letters: np.ndarray, inside: np.ndarray):
    """For each pixel, how far it goes from the background colour (0) to the letters' colour (1)."""
    behind = inside & ~(grow(_filled(letters).astype(np.uint8), 2) > 0)
    if behind.sum() < 20 or letters.sum() < 5:
        return None
    f = lab.astype(np.float32)
    bg = np.median(f[behind], axis=0)
    d = np.median(f[letters], axis=0) - bg
    n2 = float(d @ d)
    if n2 < 30 ** 2:
        return None
    v = f - bg
    toward = v @ d / n2
    aside = np.linalg.norm(v - toward[..., None] * d, axis=2)
    return toward, aside < 0.4 * np.linalg.norm(v, axis=2) + 6


def plane(crop: np.ndarray, known: np.ndarray) -> Optional[Tuple[np.ndarray, float]]:
    """Fit a colour gradient to the known pixels. Returns the fill and its worst error."""
    ys, xs = np.nonzero(known)
    if len(ys) < 30:
        return None
    if len(ys) > 4000:
        s = np.linspace(0, len(ys) - 1, 4000).astype(int)
        ys, xs = ys[s], xs[s]
    h, w = crop.shape[:2]
    A = np.stack([xs / w, ys / h, np.ones(len(ys))], 1)
    B = crop[ys, xs].astype(np.float64)
    fit = np.linalg.lstsq(A, B, rcond=None)[0]
    err = np.abs(A @ fit - B).max(axis=1)
    ok = err <= max(6.0, np.percentile(err, 90))
    fit = np.linalg.lstsq(A[ok], B[ok], rcond=None)[0]
    err = np.abs(A @ fit - B).max(axis=1)
    gx, gy = np.meshgrid(np.arange(w) / w, np.arange(h) / h)
    fill = np.stack([gx, gy, np.ones_like(gx)], 2) @ fit
    return np.clip(fill, 0, 255).astype(np.float32), float(np.percentile(err, 97))


FLAT_ERROR = 9.0


def grow(mask: np.ndarray, px: int) -> np.ndarray:
    px = max(1, int(px))
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * px + 1, 2 * px + 1))
    return cv2.dilate(mask, k)


def encode_mask(mask: np.ndarray) -> str:
    return base64.b64encode(cv2.imencode(".png", mask)[1].tobytes()).decode()


def decode_mask(text: str) -> np.ndarray:
    return cv2.imdecode(np.frombuffer(base64.b64decode(text), np.uint8), cv2.IMREAD_GRAYSCALE)


def _hex(bgr) -> str:
    b, g, r = (int(round(float(v))) for v in bgr)
    # Compression rarely leaves pure black or white intact.
    if min(r, g, b) >= 238:
        r = g = b = 255
    if max(r, g, b) <= 22:
        r = g = b = 0
    return f"#{r:02x}{g:02x}{b:02x}"


def _marks_beside(lab: np.ndarray, letters: np.ndarray, left: float, right: float, height: float) -> np.ndarray:
    """Small coloured marks next to the text, such as a status dot. They are not letters."""
    f = lab.astype(np.float32)
    out = np.zeros(letters.shape, np.uint8)
    behind = ~(grow(letters.astype(np.uint8), 3) > 0)
    if behind.sum() < 20:
        return out
    text = np.median(f[letters], axis=0)
    odd = (np.linalg.norm(f - np.median(f[behind], axis=0), axis=2) > 30) & (np.linalg.norm(f - text, axis=2) > 40)
    # Vivid only: shades of the picture behind the text are not marks.
    odd &= np.hypot(f[:, :, 1] - 128, f[:, :, 2] - 128) > 35
    n, ids, stats, _ = cv2.connectedComponentsWithStats(odd.astype(np.uint8), connectivity=8)
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if abs(y + h / 2 - letters.shape[0] / 2) > 0.35 * height:
            continue        # above or below, not beside
        middle = x + w / 2
        beside = middle < left + 0.35 * height or middle > right - 0.35 * height
        # Round or square, which almost no letter is.
        if beside and 0.03 * height ** 2 < area < 1.2 * height ** 2 and max(w, h) < 1.2 * height \
                and area > 0.65 * w * h and max(w, h) < 1.6 * min(w, h):
            out[ids == i] = 255
    return out


def _cover_gaps(mask: np.ndarray, poly: np.ndarray, height: float, ends) -> np.ndarray:
    """The reader saw text all along the box. Where no letters were isolated, cover everything."""
    inked, box = mask.any(axis=0), poly.any(axis=0)
    out, start = mask.copy(), None
    margin = int(0.15 * height)
    cols = np.nonzero(box)[0]
    cols = cols[(cols >= ends[0]) & (cols <= ends[1])]     # what lies beside the text is not ours
    if not len(cols):
        return out
    for x in range(cols[0] + margin, cols[-1] - margin + 2):
        empty = x <= cols[-1] - margin and not inked[x]
        if empty and start is None:
            start = x
        elif not empty and start is not None:
            if x - start > 0.45 * height:       # wider than a space, once the letters are grown
                a, b = max(0, start - margin), x + margin
                out[:, a:b] = np.maximum(out[:, a:b], poly[:, a:b])
            start = None
    return out


def analyse(crops: List[np.ndarray], poly: np.ndarray, height: float, still: bool = True) -> dict:
    """Study several sightings of one line. All crops share the same framing."""
    letters = glyphs(crops, poly, height, still)
    lab = cv2.cvtColor(np.median(np.stack(crops), axis=0).astype(np.uint8), cv2.COLOR_BGR2LAB)
    cols = np.nonzero(letters.any(axis=0))[0]
    marks = _marks_beside(lab, letters, cols[0], cols[-1] + 1, height) if len(cols) else np.zeros_like(poly)
    keep = grow(marks, 2) if marks.any() else marks     # with its soft edge
    aside = np.zeros(letters.shape, bool)       # everything on the mark's side of the text
    if marks.any():
        for x in np.nonzero(marks.any(axis=0))[0]:
            if x < letters.shape[1] / 2:
                aside[:, :x + 2] = True
            else:
                aside[:, x - 1:] = True
        if (letters & ~aside).sum() > 0.7 * letters.sum():
            letters = letters & ~aside
        else:
            marks, keep, aside = np.zeros_like(poly), np.zeros_like(poly), np.zeros_like(aside)
    # Prefer the sighting where the letters stand out most: not one taken during a fade.
    near = (grow(letters.astype(np.uint8), 3) > 0) & ~letters

    def strength(c):
        return np.linalg.norm(np.median(c[letters], axis=0) - np.median(c[near], axis=0)) if near.any() else 0
    crop = max(crops, key=strength)
    m8 = letters.astype(np.uint8) * 255

    # Colour, from the inside of the strokes.
    dist = cv2.distanceTransform(m8, cv2.DIST_L2, 3)
    half = float(np.percentile(dist[letters], 90))
    core = letters & (dist >= 0.7 * half)
    if half < 2.5 and near.any():
        # Thin strokes are blended with the background: trust the pixels that differ from it most.
        contrast = np.linalg.norm(crop.astype(np.float32) - np.median(crop[near], axis=0), axis=2)
        core = letters & (contrast >= np.percentile(contrast[letters], 80))
    color = np.median(crop[core], axis=0)
    ys, xs = np.nonzero(letters)
    top, bottom = np.percentile(ys, 0.5), np.percentile(ys, 99.5) + 1
    left, right = np.percentile(xs, 0.2), np.percentile(xs, 99.8) + 1

    # Outline: a uniform ring around the letters, unlike both the letters and what is further out.
    outline, outline_color = 0.0, "#000000"
    reach = int(max(3, 0.16 * height))
    away = cv2.distanceTransform(255 - m8, cv2.DIST_L2, 3)
    far = crop[(away > reach) & (away < reach * 2.5)]
    ring = (away > 1.0) & (away <= 2.2)
    if ring.any() and len(far) > 20:
        ring_color = np.median(crop[ring], axis=0)
        far_dist = np.linalg.norm(far.astype(float) - ring_color, axis=1)
        spread = np.percentile(np.linalg.norm(crop[ring].astype(float) - ring_color, axis=1), 70)
        if np.median(far_dist) > 45 and np.linalg.norm(ring_color - color) > 90 and spread < 55:
            width = 2.0
            for d in range(2, reach + 1):
                band = crop[(away > d) & (away <= d + 1)].astype(float)
                if len(band) and np.median(np.linalg.norm(band - ring_color, axis=1)) < 45:
                    width = d + 1.0
                else:
                    break
            outline, outline_color = width, _hex(ring_color)

    region = grow(poly, 1) > 0
    clear = grow(m8, max(3, round(outline + 0.12 * height)))
    # Pieces of letters that were left aside, for instance where they touch the edge of the box.
    more = _along(lab, letters, poly > 0)
    reach_l, reach_r = left, right      # how far the letters' colour goes, on either side
    if more is not None:
        like = (poly > 0) & ~aside & more[1]
        cols = np.nonzero((like & (more[0] > 0.6)).sum(axis=0) >= 2)[0]
        if len(cols):
            a, b = cols[0], cols[-1]
            # Faint ends such as "..." follow the last letter closely; an icon stands further off.
            near = max(2, 0.25 * height)
            faint = np.nonzero((like & (more[0] > 0.4)).any(axis=0))[0]
            for c in faint[faint > b]:
                if c - b > near:
                    break
                b = c
            for c in faint[faint < a][::-1]:
                if a - c > near:
                    break
                a = c
            reach_l, reach_r = min(left, a), max(right, b + 1)
        rest = (poly > 0) & ~aside & (clear == 0) & (more[0] > 0.3) & more[1]
        if rest.sum() < 0.25 * (poly > 0).sum():
            clear = np.maximum(clear, grow(rest.astype(np.uint8) * 255, 2) if rest.any() else 0)
    ends = (reach_l - 0.2 * height, reach_r + 0.2 * height) if more is not None or marks.any() else (0, poly.shape[1])
    clear = _cover_gaps(clear, poly, height, ends)
    keep[grow(m8, 1) > 0] = 0
    known = region & (clear == 0)
    flats = []
    for c in crops:
        p = plane(c, known)
        flats.append(p[1] if p else 999.0)
    # A shadow or glow can reach further than the mask; a flat background is repainted whole.
    flat = float(np.median(flats)) < FLAT_ERROR
    mask = np.where(region, 255, 0).astype(np.uint8) if flat else clear
    return dict(color=_hex(color), outline=outline, outline_color=outline_color,
                extent=(float(left), float(top), float(right), float(bottom)),
                reach=(float(reach_l), float(reach_r)), profile=letters.sum(axis=1).astype(np.float32), flat=flat, mask=mask,
                letters=grow(m8, round(outline) + 1), keep=keep)


def fallback(poly: np.ndarray) -> dict:
    """Used when a text cannot be studied: it stays editable, and its whole box is erased."""
    ys, xs = np.nonzero(poly) if poly.any() else np.nonzero(np.ones_like(poly))
    return dict(color="#ffffff", outline=0.0, outline_color="#000000",
                extent=(float(xs.min()), float(ys.min()), float(xs.max() + 1), float(ys.max() + 1)),
                profile=(poly > 0).sum(axis=1).astype(np.float32), flat=False, mask=poly)
