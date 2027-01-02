"""Optional held-out model selection and periodic graph-cut blending."""
import math
import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation
from geometry import LENSES, p_to_theta


def undistort(p, r, k):
    # Invert measured/r = x + k*x^3 on the monotone branch (|k| <= .08).
    x = p / r
    for _ in range(5):
        x -= (x + k*x**3 - p/r) / (1 + 3*k*x*x)
    return x*r


def auto_calibrate(shots, feats=None, pairs=None):
    from sphere_stitch import features, match_pairs, calibrate, _rays
    if feats is None:
        feats = features(shots)
    if pairs is None:
        pairs = match_pairs(feats)
    train = {ij: m[np.arange(len(m)) % 5 != 0] for ij, m in pairs.items()}
    test = {ij: m[::5] for ij, m in pairs.items() if len(m)}
    if sum(map(len, test.values())) < 10:
        raise ValueError('Not enough matches for model selection')
    r = np.mean([s.r for s in shots])
    scale = r / (math.pi/2)
    candidates = []
    for model in LENSES:
        try:
            cal = calibrate(shots, lens=model, feats=feats, pairs=train)
        except (ValueError, RuntimeError):
            continue
        if max(np.linalg.norm(R - np.eye(3)) for R in cal['R']) < .05:
            continue
        x0 = np.r_[Rotation.from_matrix(cal['R'][1:]).as_rotvec().ravel(), 0., 0.]

        def unpack(x):
            return [np.eye(3), *Rotation.from_rotvec(x[:-2].reshape(-1, 3)).as_matrix()], cal['f']*np.exp(x[-2]), x[-1]

        def residual(x, matches):
            rotations, f, k = unpack(x)
            rays = [_rays(undistort(v['p'], s.r, k), v['a'], model, f) @ R.T
                    for s, v, R in zip(shots, feats, rotations)]
            return scale*np.vstack([rays[i][m[:, 0]]-rays[j][m[:, 1]] for (i,j), m in matches.items()])

        limit = np.r_[np.full(len(x0)-2, np.inf), .15, .08]
        fit = least_squares(lambda x: residual(x, cal['inliers']).ravel(), x0,
                            bounds=(-limit, limit), loss='soft_l1', max_nfev=30)
        for x in ([x0, fit.x] if fit.success else [x0]):
            Rs, f, k = unpack(x)
            rim = undistort(r, r, k)
            if (model == 'ORTHOGONAL' and rim > f) or (model == 'EQUISOLID' and rim >= 2*f):
                continue
            fov = math.degrees(2*p_to_theta(model, rim, f))
            if not 60 <= fov <= 260:
                continue
            err = np.linalg.norm(residual(x, test), axis=1)
            score = np.mean(np.minimum(err, 4)**2) + (.005 if k else 0)
            candidates.append((score, dict(R=Rs, lens=model, f=f, radial_k=float(k),
                fov_deg=fov, validation_count=len(err), validation_score=float(score),
                within_2px=int((np.linalg.norm(residual(x, pairs), axis=1) < 2).sum()),
                pool=sum(map(len, pairs.values())))))
    if not candidates:
        raise ValueError('No supported model with sufficient overlap and rotation')
    return min(candidates, key=lambda entry: entry[0])[1]


def robust_gains(n, tiles):
    """Fit log brightness offsets from overlap histograms, ignoring clipping and shadows."""
    from sphere_stitch import _overlaps
    hist = {}
    for _, warped in tiles:
        for i, j, a, b in _overlaps(warped):
            a, b = a.mean(1), b.mean(1)
            use = (a > 12) & (b > 12) & (a < 243) & (b < 243)
            bins = np.rint(256*np.log(b[use]/a[use])).clip(-256, 256).astype(int)
            hist.setdefault((i,j), np.zeros(513))[:] += np.bincount(bins+256, minlength=513)
    A, rhs = np.eye(n)*.02, np.zeros(n)
    for (i,j), counts in hist.items():
        if counts.sum() < 100:
            continue
        delta = (np.searchsorted(counts.cumsum(), counts.sum()/2)-256)/256
        v = np.zeros(n)
        v[i], v[j] = 1, -1
        weight = min(1., counts.sum()/5000)
        A += weight*np.outer(v, v)
        rhs += weight*v*delta
    return np.clip(np.exp(np.linalg.solve(A, rhs)), .5, 2.)


def multiband(images, masks):
    """Estimate seams at thumbnail scale, blend full resolution with longitude padding."""
    h, w = masks[0].shape
    pad = min(64, w//4)
    def wrap(a):
        return cv2.copyMakeBorder(a, 0, 0, pad, pad, cv2.BORDER_WRAP)
    size = (w+2*pad, h)
    factor = min(1., 768/size[0])
    small = tuple(round(v*factor) for v in size)
    thumbs = [cv2.resize(wrap(im), small, interpolation=cv2.INTER_AREA).astype('float32') for im in images]
    seeds = [cv2.UMat(cv2.resize(wrap(m), small, interpolation=cv2.INTER_NEAREST)) for m in masks]
    finder = cv2.detail_GraphCutSeamFinder('COST_COLOR_GRAD')
    finder.find(thumbs, [(0, 0)]*len(images), seeds)
    blender = cv2.detail_MultiBandBlender(0, min(5, int(math.log2(h))-1))
    blender.prepare((0, 0, *size))
    for image, mask, seed in zip(images, masks, seeds):
        seam = cv2.resize(seed.get(), size, interpolation=cv2.INTER_NEAREST)
        selected = cv2.dilate(seam, None) & wrap(mask)
        blender.feed(wrap(image).astype('int16'), selected, (0, 0))
    out, valid = blender.blend(None, None)
    return np.clip(out[:, pad:pad+w], 0, 255).astype('uint8'), valid[:, pad:pad+w] != 0
