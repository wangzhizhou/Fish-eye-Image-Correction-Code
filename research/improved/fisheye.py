"""Command-line entry for automatic detection, single-image correction and sphere stitching."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import cv2
import numpy as np

from circle_radial import estimate_circle
from geometry import Axis, Camera, LENSES, Output, latlon_rays
from sphere_stitch import Shot, calibrate, render, rig_calibration


def read_image(path):
    # Decode bytes instead of passing Unicode Windows filenames to OpenCV.
    data = np.frombuffer(path.read_bytes(), np.uint8)
    img = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    if img is None:
        raise ValueError(f'Cannot decode {path}')
    return img


def write_image(path, img):
    ok, data = cv2.imencode(path.suffix.lower(), img)
    if not ok:
        raise OSError(f'Cannot encode {path}')
    path.write_bytes(data.tobytes())


def prepare(img, circle=None, scale=1.):
    """Manual circles use original (per-eye) pixel coordinates, before resizing."""
    if not 0 < scale <= 1:
        raise ValueError('Scale must be in (0, 1]')
    if scale != 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    h, w = img.shape[:2]
    if max(w, h) >= 32767:
        raise ValueError('Input too large for remap; reduce --scale')
    if circle is None:
        cx, cy, r, method = estimate_circle(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    else:
        cx, cy, r = map(float, circle)
        cx, cy, r = (cx + 0.5)*scale - 0.5, (cy + 0.5)*scale - 0.5, r*scale
        method = 'manual'
    if not (0 <= cx < w and 0 <= cy < h and 2 < r <= math.hypot(w, h)):
        raise ValueError('Invalid circle: expected a centre inside the image and a positive, usable radius')
    shot = Shot(img, float(cx), float(cy), float(r))
    return shot, dict(method=method, circle=[shot.cx, shot.cy, shot.r], input_size=[w, h])


def field_angle(lens, degrees):
    if not 0 < degrees < 360 or (lens == 'ORTHOGONAL' and degrees > 180):
        raise ValueError('Full FOV must be in (0, 360) degrees, at most 180 for ORTHOGONAL')
    return math.radians(degrees)


def correct(shot, lens='EQUISOLID', fov=180., omega=90.):
    """Linear longitude, LCCP latitude. CLI angles are degrees, geometry uses radians."""
    if not 0 < omega < 135:
        raise ValueError('Omega must be in (0, 135) degrees')
    cam = Camera(shot.cx, shot.cy, shot.r, lens, field_angle(lens, fov))
    grid = Output(lat=Axis('lccp', math.radians(omega))).resolve(cam)
    if max(grid.width, grid.height) >= 32767 or grid.width * grid.height > 100_000_000:
        raise ValueError('Output too large; reduce --scale or choose a smaller --omega')
    out = np.zeros((grid.height, grid.width, 3), np.uint8)
    lon = grid.col_to_lon(np.arange(grid.width))
    for top in range(0, grid.height, 64):
        block = out[top:top+64]
        lat = grid.row_to_lat(np.arange(top, top+len(block)))
        u, v, valid = cam.rays_to_pixels(latlon_rays(lon, lat[:, None]))
        h, w = shot.img.shape[:2]
        valid &= (u >= 0) & (u <= w-1) & (v >= 0) & (v <= h-1)
        block[:] = cv2.remap(shot.img, u.astype('float32'), v.astype('float32'), cv2.INTER_LINEAR)
        block[~valid] = 0
    return out


def _inputs(paths, output):
    if len(paths) == 1 and paths[0].is_dir():
        paths = sorted(p for p in paths[0].iterdir() if p.is_file() and
                       p.suffix.lower() in ('.jpg', '.jpeg', '.png', '.bmp', '.tif', '.tiff')
                       and p.resolve() != output.resolve())
    if not paths:
        raise ValueError('No images found')
    if output.resolve() in {p.resolve() for p in paths}:
        raise ValueError('Choose an output different from the input files')
    return paths


def stitch(args):
    if args.auto and (args.lens or args.fov is not None):
        raise ValueError('--auto selects both lens and FOV')
    paths = _inputs(args.inputs, args.output)
    rig = None
    if args.rig:
        if args.output.resolve() == args.rig.resolve():
            raise ValueError('Output would overwrite the rig file')
        if args.circle or args.lens or args.fov is not None:
            raise ValueError('--rig specifies its own circle, lens and FOV per image')
        rig = json.loads(args.rig.read_text(encoding='utf-8-sig'))
        if not isinstance(rig, list) or not all(isinstance(item, dict) for item in rig):
            raise ValueError('Rig JSON must be an array of camera objects')
    images = (read_image(p) for p in paths)
    n = len(paths)
    if n == 1 and (args.dual or rig is not None):
        frame = next(images)
        if frame.shape[1] % 2:
            raise ValueError('Side-by-side dual input must have even width')
        images = np.hsplit(frame, 2)
        n = 2
    if n < 2 or (args.dual and n != 2) or (rig is not None and len(rig) != n):
        raise ValueError('Need 2+ views, exactly two for --dual, one rig entry per view')
    shots, views = [], []
    for i, img in enumerate(images):
        circle = args.circle if rig is None else rig[i]['circle']
        try:
            shot, info = prepare(img, circle, args.scale)
        except ValueError as exc:
            raise ValueError(f'View {i+1}: {exc}') from exc
        shots.append(shot)
        views.append(info)
    lens = args.lens or 'EQUISOLID'
    angle = field_angle(lens, 180 if args.fov is None else args.fov)
    result = dict(views=views)
    if rig is not None:
        cal = rig_calibration(shots, [v['lens'] for v in rig],
                              [field_angle(v['lens'], v['fov']) for v in rig], [v['R'] for v in rig])
        result.update(mode='rig')
    elif args.dual:
        # Upright front and rear views, both with +Y up. Not an extrinsic estimator.
        cal = rig_calibration(shots, [lens]*2, [angle]*2, [np.eye(3), np.diag([-1., 1., -1.])])
        result.update(mode='dual', lens=lens, fov_deg=math.degrees(angle))
    else:
        if len({v.img.shape[:2] for v in shots}) != 1:
            raise ValueError('Shared-focal alignment needs equal image sizes; use --rig for independent cameras')
        if args.auto:
            from quality import auto_calibrate
            cal = auto_calibrate(shots)
            result.update({k: cal[k] for k in ('radial_k', 'validation_count', 'validation_score')})
        else:
            cal = calibrate(shots, lens=lens, fov0=angle, refine_f=args.fov is None)
        result.update(mode='matched', lens=cal['lens'], fov_deg=cal['fov_deg'],
                      within_2px=cal['within_2px'], matches=cal['pool'])
    pano, info = render(shots, cal, width=args.width, gains=not args.no_gains, blend=args.blend)
    result.update(info)
    write_image(args.output, pano)
    return result


def parser():
    p = argparse.ArgumentParser(description=__doc__, epilog='Run gui for the desktop application.')
    cmds = p.add_subparsers(dest='command', required=True)
    detect = cmds.add_parser('detect', help='Estimate a circular or partially clipped lens rim')
    single = cmds.add_parser('correct', help='Unwrap one fisheye to a cylindrical view')
    multi = cmds.add_parser('stitch', help='Stitch two or more fisheye images on the sphere')
    detect.add_argument('input', type=Path)
    single.add_argument('input', type=Path)
    single.add_argument('--omega', type=float, default=90., help='LCCP angle in degrees (default 90)')
    for cmd in (single, multi):
        cmd.add_argument('-o', '--output', required=True, type=Path)
        cmd.add_argument('--circle', nargs=3, type=float, metavar=('CX', 'CY', 'R'), help='Original pixels, per eye')
        cmd.add_argument('--lens', choices=LENSES, help='Default EQUISOLID')
        cmd.add_argument('--fov', type=float, help='Full degrees; default 180 or fitted in matched mode')
        cmd.add_argument('--scale', type=float, default=1., help='Resize before processing, 0 < scale <= 1')
    multi.add_argument('inputs', type=Path, nargs='+', help='Ordered files or a directory (sorted by name)')
    mode = multi.add_mutually_exclusive_group()
    multi.add_argument('--blend', choices=['feather', 'multiband'], default='feather')
    mode.add_argument('--auto', action='store_true', help='Compare shared lenses and fit radial distortion on matched photos')
    mode.add_argument('--dual', action='store_true', help='Upright front/back views; two files or one side-by-side')
    mode.add_argument('--rig', type=Path, help='Per-view calibrated JSON, no feature matching')
    multi.add_argument('--width', type=int, default=2048, help='Panorama width, rounded up to even')
    multi.add_argument('--no-gains', action='store_true', help='Disable exposure compensation')
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv in (['gui'], ['gui', '--smoke-test']):
        from studio import launch
        launch(smoke=len(argv) == 2)
        return 0
    args = parser().parse_args(argv)
    try:
        if args.command == 'stitch':
            result = stitch(args)
        elif args.command == 'detect':
            _, result = prepare(read_image(args.input))
        else:
            _inputs([args.input], args.output)
            shot, result = prepare(read_image(args.input), args.circle, args.scale)
            image = correct(shot, args.lens or 'EQUISOLID', 180 if args.fov is None else args.fov, args.omega)
            write_image(args.output, image)
            result.update(size=list(image.shape[1::-1]))
        print(json.dumps(result, allow_nan=False))
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, OverflowError, cv2.error) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
