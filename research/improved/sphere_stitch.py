"""T6 (improvement proposal): stitch circular fisheye shots directly on the unit sphere.

Instead of correcting each fisheye to a cylinder and feeding the results to cv::Stitcher (which
assumes pinhole images; program/main.cpp), each fisheye pixel is turned into a ray with the lens
model, the shots are related by pure rotations (tripod, fixed viewpoint), and the panorama is
rendered as a true 360 x 180 equirectangular image -- exactly what program/viewer.cpp assumes.

  1. SIFT keypoints inside each fisheye circle -> rays (lens model, circle).
  2. All image pairs: kNN ratio test (0.75) + mutual consistency (both are the rules described in
     the thesis, ch. 5.2.1) -> RANSAC rotation (Kabsch on 3 rays, inlier angle < 2 fisheye px).
  3. Global refinement (scipy least_squares, Huber): rotations of shots 1..n-1 and ONE shared focal
     length f (=> the lens field of view is estimated from the data: self-calibration, T4).
  4. Level the panorama with the pan axis, gain compensation, feathered blending, equirect output
     in the viewer's convention (row <-> acos(z_world), column <-> atan2(y_world, x_world)).
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass

import cv2
import numpy as np
from scipy.optimize import least_squares
from scipy.spatial.transform import Rotation

from geometry import LENSES, p_to_theta, focal, theta_to_p


@dataclass
class Shot:
    img: np.ndarray
    cx: float
    cy: float
    r: float


def _kabsch(A, B):
    """rotation R minimising sum |R b - a|^2  (rows of A, B are unit rays)"""
    Hm = B.T @ A
    U, _, Vt = np.linalg.svd(Hm)
    D = np.diag([1, 1, np.sign(np.linalg.det(Vt.T @ U.T))])
    return Vt.T @ D @ U.T


def _rays(p, alpha, lens, f):
    th = p_to_theta(lens, p, f)
    return np.stack([np.sin(th) * np.cos(alpha), np.sin(th) * np.sin(alpha), np.cos(th)], -1)


def features(shots, nfeat=6000, margin=6):
    sift = cv2.SIFT_create(nfeatures=nfeat)
    out = []
    for index, s in enumerate(shots):
        if s.r <= margin:
            raise ValueError(f'Image {index+1}: lens circle is too small for feature detection')
        g = cv2.cvtColor(s.img, cv2.COLOR_BGR2GRAY)
        mask = np.zeros_like(g)
        cv2.circle(mask, (int(round(s.cx)), int(round(s.cy))), int(s.r - margin), 255, -1)
        kp, des = sift.detectAndCompute(g, mask)
        if des is None or len(kp) < 15:
            raise ValueError(f'Image {index+1}: not enough SIFT features; use textured overlap or a calibrated rig')
        pts = np.array([k.pt for k in kp], float)
        xc, yc = pts[:, 0] - s.cx, -(pts[:, 1] - s.cy)
        out.append(dict(p=np.hypot(xc, yc), a=np.arctan2(yc, xc), des=des, pts=pts))
    return out


def match_pairs(feats, ratio=0.75):
    bf = cv2.BFMatcher(cv2.NORM_L2)
    pairs = {}
    for i, j in itertools.combinations(range(len(feats)), 2):
        def one_way(a, b):
            m = bf.knnMatch(feats[a]["des"], feats[b]["des"], k=2)
            return {x.queryIdx: x.trainIdx for x, y in (mm for mm in m if len(mm) == 2) if x.distance < ratio * y.distance}
        ab, ba = one_way(i, j), one_way(j, i)
        mutual = [(q, t) for q, t in ab.items() if ba.get(t) == q]        # symmetric rule
        if len(mutual) >= 8:
            pairs[(i, j)] = np.array(mutual, int)
    return pairs


def ransac_rotation(a, b, thr, iters=3000, seed=0):
    rng = np.random.default_rng(seed)
    best = None
    for _ in range(iters):
        idx = rng.choice(len(a), 3, replace=False)
        R = _kabsch(a[idx], b[idx])
        ang = np.arccos(np.clip(np.sum((b @ R.T) * a, 1), -1, 1))
        inl = ang < thr
        if best is None or inl.sum() > best[1].sum():
            best = (R, inl)
    R = _kabsch(a[best[1]], b[best[1]])
    ang = np.arccos(np.clip(np.sum((b @ R.T) * a, 1), -1, 1))
    return R, ang < thr


def _solve(obs, n, lens, f0, x0, refine_f, scale):
    def unpack(x):
        Rs = [np.eye(3)] + [Rotation.from_rotvec(x[3 * k:3 * k + 3]).as_matrix() for k in range(n - 1)]
        return Rs, (f0 * math.exp(x[-1]) if refine_f else f0)

    def resid(x):
        Rs, f = unpack(x)
        return np.concatenate([(_rays(pi, ai, lens, f) @ Rs[i].T - _rays(pj, aj, lens, f) @ Rs[j].T).ravel()
                               for i, j, pi, ai, pj, aj in obs])

    # Unbounded f -> infinity collapses all rays to the optical axis.
    upper = np.full_like(x0, np.inf)
    upper[-1] = math.log(4.)
    sol = least_squares(resid, x0, loss="huber", f_scale=scale, x_scale="jac", bounds=(-upper, upper))
    if not sol.success or abs(sol.x[-1]) >= upper[-1] - 1e-5:
        raise ValueError('Unstable focal length fit; check overlap or supply a calibrated rig')
    return sol.x, unpack(sol.x)


def _angles(obs_all, Rs, lens, f):
    return [np.arccos(np.clip(np.sum((_rays(pi, ai, lens, f) @ Rs[i].T) * (_rays(pj, aj, lens, f) @ Rs[j].T), 1), -1, 1))
            for i, j, pi, ai, pj, aj in obs_all]


def _connected(edges, n):
    reached = {0}
    while True:
        before = len(reached)
        for i, j in edges:
            if i in reached or j in reached:
                reached.update((i, j))
        if before == len(reached):
            return before == n


def calibrate(shots, lens="EQUIDISTANCE", fov0=math.pi, refine_f=True, feats=None, pairs=None, px_thr=2.0,
              loose_deg=1.5, eval_matches=None):
    """returns dict with rotations (camera k -> camera 0), f, fov, residual statistics.
    Stage 1: RANSAC per pair with a loose angular threshold (robust to a wrong initial f).
    Stage 2: global refinement; inliers re-selected at px_thr with the refined model; refined again.
    eval_matches: optional {(i,j): match array} on which the final residuals are ALSO reported
    (used to compare lens models on one common observation set)."""
    n = len(shots)
    if n < 2:
        raise ValueError('Stitching requires at least two views')
    if not 0 < fov0 < 2 * math.pi or (lens == 'ORTHOGONAL' and fov0 > math.pi):
        raise ValueError('Invalid field of view for lens model')
    feats = features(shots) if feats is None else feats
    pairs = match_pairs(feats) if pairs is None else pairs
    r_mean = float(np.mean([s.r for s in shots]))
    f0 = focal(lens, r_mean, fov0)
    rel, inl = {}, {}
    for (i, j), m in pairs.items():
        if len(m) < 15:
            continue
        a = _rays(feats[i]["p"][m[:, 0]], feats[i]["a"][m[:, 0]], lens, f0)
        b = _rays(feats[j]["p"][m[:, 1]], feats[j]["a"][m[:, 1]], lens, f0)
        R, ok = ransac_rotation(a, b, math.radians(loose_deg))
        if ok.sum() >= 15:
            rel[(i, j)], inl[(i, j)] = R, m[ok]
    Rabs = {0: np.eye(3)}
    while len(Rabs) < n:
        grown = False
        for (i, j), R in sorted(rel.items(), key=lambda kv: -len(inl[kv[0]])):
            if i in Rabs and j not in Rabs:
                Rabs[j] = Rabs[i] @ R; grown = True
            elif j in Rabs and i not in Rabs:
                Rabs[i] = Rabs[j] @ R.T; grown = True
        if not grown:
            raise RuntimeError(f"shots not connected: {sorted(set(range(n)) - set(Rabs))}")
    closure = None
    if all((k, k + 1) in rel for k in range(n - 1)) and (0, n - 1) in rel:
        C = np.eye(3)
        for k in range(n - 1):
            C = C @ rel[(k, k + 1)]
        C = C @ rel[(0, n - 1)].T
        closure = float(np.degrees(Rotation.from_matrix(C).magnitude()))

    mk = lambda mm: [(i, j, feats[i]["p"][m[:, 0]], feats[i]["a"][m[:, 0]], feats[j]["p"][m[:, 1]], feats[j]["a"][m[:, 1]])
                     for (i, j), m in mm.items()]
    x = np.concatenate([Rotation.from_matrix(Rabs[k]).as_rotvec() for k in range(1, n)] + [np.zeros(1)])
    x, (Rs, f) = _solve(mk(inl), n, lens, f0, x, refine_f, math.radians(loose_deg) / 3)
    # stage 2: re-select inliers among ALL mutual matches with the refined model
    for _ in range(2):
        allobs = mk(pairs)
        angs = _angles(allobs, Rs, lens, f)
        thr = px_thr / f
        new = {k: pairs[k][a < thr] for k, a in zip(pairs, angs) if (a < thr).sum() >= 15}
        if not _connected(new, n):      # do not leave an isolated camera unconstrained
            break
        inl = new
        x, (Rs, f) = _solve(mk(inl), n, lens, f0, x, refine_f, thr)
    angs = np.concatenate(_angles(mk(inl), Rs, lens, f))
    fov = 2 * float(p_to_theta(lens, r_mean, f))
    pool = np.concatenate(_angles(mk(pairs), Rs, lens, f)) * f          # every mutual match, in fisheye px
    within = {f"within_{t}px": int((pool < t).sum()) for t in (1, 2, 4)}
    w2 = pool[pool < 2]
    out = dict(lens=lens, R=Rs, f=f, f0=f0, fov_deg=math.degrees(fov), pairs={k: int(len(v)) for k, v in inl.items()},
               n_obs=int(angs.size), rms_deg=float(np.degrees(np.sqrt(np.mean(angs ** 2)))),
               median_deg=float(np.degrees(np.median(angs))), rms_px=float(np.sqrt(np.mean(angs ** 2)) * f),
               loop_closure_deg=closure, inliers=inl, feats=feats, matches=pairs,
               pool=int(pool.size), rms_within_2px=float(np.sqrt(np.mean(w2 ** 2))) if w2.size else None, **within)
    if eval_matches is not None:
        ea = np.concatenate(_angles(mk(eval_matches), Rs, lens, f))
        out.update(common_n=int(ea.size), common_rms_px=float(np.sqrt(np.mean(ea ** 2)) * f),
                   common_median_px=float(np.median(ea) * f))
    return out


def pan_axis_frame(Rs):
    """world frame: z = pan axis (up), x = horizontal component of shot 0's optical axis."""
    axes = []
    for R in Rs[1:]:
        rv = Rotation.from_matrix(R).as_rotvec()
        if np.linalg.norm(rv) > 1e-3:
            axes.append(rv / np.linalg.norm(rv))
    up = np.mean([a if a[1] >= 0 else -a for a in axes], 0) if axes else np.zeros(3)
    zc = np.array([0.0, 0.0, 1.0])
    if np.linalg.norm(up[:2]) < 1e-6:
        up = np.array([0., 1., 0.])
    up /= np.linalg.norm(up)
    ex = zc - (zc @ up) * up; ex /= np.linalg.norm(ex)
    ey = np.cross(up, ex)
    return np.stack([ex, ey, up])            # rows: world axes expressed in camera-0 coordinates


def rig_calibration(shots, lenses, fovs, rotations):
    """Known camera-to-rig rotations and full FOVs (radians); no overlap required."""
    if len(shots) < 2 or not len(shots) == len(lenses) == len(fovs) == len(rotations):
        raise ValueError('Need one lens, FOV and rotation per view, at least two views')
    fs, Rs = [], []
    for s, lens, fov, matrix in zip(shots, lenses, fovs, rotations):
        if lens not in LENSES or not 0 < fov < 2*math.pi or (lens == 'ORTHOGONAL' and fov > math.pi):
            raise ValueError('Invalid lens or field of view')
        R = np.asarray(matrix, float)
        if (R.shape != (3, 3) or not np.allclose(R.T @ R, np.eye(3), atol=1e-5)
                or not np.isclose(np.linalg.det(R), 1)):
            raise ValueError('Each camera-to-rig rotation must be a proper 3x3 rotation')
        fs.append(float(focal(lens, s.r, fov)))
        Rs.append(R)
    # The rig specifies its own horizon. +Y is up, +Z is longitude 0.
    return dict(R=Rs, frame=np.eye(3)[[2, 0, 1]], lenses=lenses, focals=fs)


def _warp(s, rays, lens, f, feather, k=0.):
    """Return only actual sensor samples, not the black padded area of a clipped circle."""
    h, w = s.img.shape[:2]
    th = np.arccos(np.clip(rays[..., 2], -1, 1))
    a = np.arctan2(rays[..., 1], rays[..., 0])
    p = theta_to_p(lens, th, f)
    if k:
        p = np.minimum(p, 1.25*s.r)
        p *= 1 + k*(p/s.r)**2
    mx = (s.cx + p * np.cos(a)).astype(np.float32)
    my = (s.cy - p * np.sin(a)).astype(np.float32)
    edge = np.minimum(np.minimum(mx, w-1-mx), np.minimum(my, h-1-my))
    valid = (edge >= 0) & (p <= s.r - 2)
    if lens == 'ORTHOGONAL':  # sin(theta) decreases again behind the optical hemisphere
        valid &= th <= math.pi/2
    weight = valid.astype(float)
    if feather:
        weight *= np.clip(1 - p / s.r, 0, 1)
        if min(s.cx, w-1-s.cx, s.cy, h-1-s.cy) < s.r:
            weight *= np.clip((edge + 1) / (0.1 * s.r), 0, 1)
    im = cv2.remap(s.img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
    return im, valid, weight


def _overlaps(warped):
    for i, j in itertools.combinations(range(len(warped)), 2):
        common = warped[i][1] & warped[j][1]
        if common.any():
            yield i, j, warped[i][0][common], warped[j][0][common]


def _gains(n, tiles):
    # Brown & Lowe gain compensation from overlap counts and intensity sums.
    counts = np.zeros((n, n))
    sums = np.zeros_like(counts)
    for _, warped in tiles:
        for i, j, a, b in _overlaps(warped):
            counts[i, j] += len(a)
            counts[j, i] += len(a)
            sums[i, j] += a.sum() / 3
            sums[j, i] += b.sum() / 3
    N = np.where(counts >= 1000, counts, 0)
    means = sums / np.maximum(counts, 1)
    A = -N * means * means.T / 10**2
    b = N.sum(axis=1) / 0.1**2
    # Isolated views have no exposure evidence; keep unit gain.
    b[b == 0] = 1
    A += np.diag((N * means**2).sum(axis=1) / 10**2 + b)
    return np.linalg.solve(A, b)


def render(shots, cal, width=None, feather=True, gains=True, lens=None, blend='feather'):
    """Render a 2:1 panorama in strips; missing samples are black, never in the blend."""
    n = len(shots)
    Rs = cal['R']
    if n < 2 or len(Rs) != n:
        raise ValueError('Expected at least two views and one rotation per view')
    if 'focals' in cal:
        fs, lenses, frame = cal['focals'], cal['lenses'], cal['frame']
    else:
        fs, lenses = [cal['f']] * n, [lens or cal['lens']] * n
        frame = pan_axis_frame(Rs)
    for s, f in zip(shots, fs):
        h, w = s.img.shape[:2]
        if not (max(w, h) < 32767 and 0 <= s.cx < w and 0 <= s.cy < h and
                np.isfinite([f, s.r]).all() and f > 0 and s.r > 2):
            raise ValueError('Invalid source size or camera parameters')
    width = int(round(2 * math.pi * np.mean(fs))) if width is None else width
    if not 2 <= width < 32767:
        raise ValueError('Panorama width must be between 2 and 32766')
    W = width + width % 2
    H = W // 2
    if blend not in ('feather', 'multiband'):
        raise ValueError('Unknown blend mode')
    if blend == 'multiband' and (W < 64 or W*H*n > 40_000_000):
        raise ValueError('Multiband needs width >=64 and at most 40M pixels across views')
    lon = (np.arange(W) + 0.5) / W * 2 * math.pi
    rows = max(1, min(256, 2_000_000 // (W * n)))

    def tiles():
        for j in range(0, H, rows):
            block = slice(j, min(H, j + rows))
            lat = (np.arange(block.start, block.stop) + 0.5) / H * math.pi
            rays = np.stack([np.outer(np.sin(lat), np.cos(lon)), np.outer(np.sin(lat), np.sin(lon)),
                             np.broadcast_to(np.cos(lat)[:, None], (len(lat), W))], -1) @ frame
            yield block, [_warp(s, rays @ R, model, f, feather, cal.get('radial_k', 0.))
                          for s, R, model, f in zip(shots, Rs, lenses, fs)]

    if blend == 'multiband':
        from quality import robust_gains, multiband
        g = robust_gains(n, tiles()) if gains else np.ones(n)
    else:
        g = _gains(n, tiles()) if gains else np.ones(n)
    pano = np.zeros((H, W, 3), np.uint8)
    if blend == 'multiband':
        images = np.zeros((n, H, W, 3), np.uint8)
        masks = np.zeros((n, H, W), np.uint8)
    covered = 0
    errors, counts = np.zeros((n, n)), np.zeros((n, n))
    for block, warped in tiles():
        acc = np.zeros_like(pano[block], dtype=float)
        wsum = np.zeros(acc.shape[:2])
        for (im, _, weight), gain in zip(warped, g):
            acc += im * (gain * weight)[..., None]
            wsum += weight
        if blend == 'multiband':
            for i, (im, valid, _) in enumerate(warped):
                images[i, block] = np.clip(im*g[i], 0, 255)
                masks[i, block] = valid.astype('uint8')*255
        covered += np.count_nonzero(wsum)
        pano[block] = np.clip(acc / np.maximum(wsum, 1e-12)[..., None], 0, 255)
        for i, j, a, b in _overlaps(warped):
            counts[i, j] += len(a)
            errors[i, j] += np.abs(a * g[i] - b * g[j]).sum() / 3
    if blend == 'multiband':
        mixed, valid = multiband(images, masks)
        use = valid & (np.count_nonzero(masks, axis=0) > 1)
        # Keep the smooth, feathered illumination field. Remove low-frequency
        # seam offsets (notably sky vignetting) with normalized periodic blur.
        sigma = max(2., W/120)
        pad = int(4*sigma)
        delta = mixed.astype(np.float32) - pano
        delta[~use] = 0
        field = cv2.copyMakeBorder(np.dstack((delta, use.astype('float32'))),
                                   0, 0, pad, pad, cv2.BORDER_WRAP)
        low = cv2.GaussianBlur(field, (0, 0), sigma)[:, pad:-pad]
        detail = delta - low[..., :3] / np.maximum(low[..., 3:], .01)
        ramp = np.minimum(1., cv2.distanceTransform(use.astype('uint8'), cv2.DIST_L2, 3)/sigma)
        # Suppress seam detail in bright, smooth sky where a hard transition
        # is more visible than a small alignment error.
        gray = cv2.cvtColor(pano, cv2.COLOR_BGR2GRAY).astype('float32')
        texture = cv2.GaussianBlur(np.abs(gray-cv2.GaussianBlur(gray, (0, 0), 2)), (0, 0), 3)
        ramp *= np.clip((160-gray)/60 + texture/5, 0., 1.)
        pano[:] = np.clip(np.rint(pano + detail*ramp[..., None]), 0, 255)
    pairs = np.argwhere(counts > 1000).tolist()
    diffs = [float(errors[i, j] / counts[i, j]) for i, j in pairs]
    return pano, dict(gains=g.tolist(), overlap_mad=diffs, overlap_pairs=pairs,
                      overlap_mad_mean=float(np.mean(diffs)) if diffs else None,
                      coverage=float(covered / (W * H)), size=[W, H])
