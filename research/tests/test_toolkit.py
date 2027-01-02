"""End-to-end toolkit checks, including the samples in issues #2 and #14."""
import json
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'research' / 'improved'))
from circle_radial import estimate_circle
from fisheye import correct, main, prepare, read_image, write_image
from geometry import Camera, Output
from sphere_stitch import Shot, _connected, _warp, calibrate, render, rig_calibration


def image(color, size=160):
    img = np.zeros((size, size, 3), np.uint8)
    cv2.circle(img, (size//2, size//2), size//2-8, color, -1)
    return img


def test_detect_and_correct(tmp_path, capsys):
    src = tmp_path / '镜头 1.png'
    out = tmp_path / 'out.png'
    write_image(src, image((90, 100, 110), 320))
    assert main(['detect', str(src)]) == 0
    assert json.loads(capsys.readouterr().out)['circle'] == pytest.approx([160, 160, 152], abs=1)
    assert main(['correct', str(src), '--fov', '160', '-o', str(out)]) == 0
    result = read_image(out)
    h, w = result.shape[:2]
    assert not result[0, 0].any()  # outside the 160-degree cap
    assert result[h//2, w//2].tolist() == [90, 100, 110]


def test_tiled_correction_matches_pixel_centres():
    img = np.random.default_rng(8).integers(0, 256, (240, 240, 3), dtype='uint8')
    shot, _ = prepare(img, (120, 120, 110))
    cam = Camera(120, 120, 110, 'EQUISOLID', np.pi)
    u, v, _ = cam.rays_to_pixels(Output().resolve(cam).rays())
    expected = cv2.remap(img, u.astype('float32'), v.astype('float32'), cv2.INTER_LINEAR)
    assert np.array_equal(correct(shot), expected)


def test_partial_arcs_and_blank():
    img = np.zeros((500, 340), np.uint8)
    cv2.circle(img, (165, 247), 256, 150, -1)
    assert estimate_circle(img)[:3] == pytest.approx([165, 247, 256], abs=3)
    with pytest.raises(ValueError, match='reliable'):
        estimate_circle(np.zeros_like(img))


def test_crop_has_no_weight_and_real_black_is_valid():
    # Same ray is inside both lens circles but outside one rectangular sensor.
    small = Shot(np.zeros((200, 80, 3), 'uint8'), 40, 100, 95)
    full = Shot(np.full((200, 200, 3), 200, 'uint8'), 100, 100, 95)
    rays = np.array([[[0., 0., 1.], [1., 0., 0.]]])
    _, ok, weights = _warp(small, rays, 'EQUISOLID', 60., True)
    assert ok.tolist() == [[True, False]] and weights[0, 1] == 0
    cal = rig_calibration([small, full], ['EQUISOLID']*2, [np.deg2rad(190)]*2, [np.eye(3)]*2)
    out, info = render([small, full], cal, width=360, gains=False, feather=False)
    assert np.all(out[90, 0] == 100) and np.all(out[90, 80] == 200)
    assert 0.48 < info['coverage'] < 0.62


def test_orthographic_does_not_mirror_rear_rays():
    shot = Shot(image((255, 255, 255)), 80, 80, 72)
    shots = [shot, shot]
    R = [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]
    cal = rig_calibration(shots, ['ORTHOGONAL']*2, [np.pi]*2, [np.eye(3), R])
    out, _ = render(shots, cal, width=360)
    assert out[90, 0].all() and out[90, 90].all()
    assert not out[90, [180, 225, 270]].any()


def test_dual_files_side_by_side_and_rig(tmp_path, capsys):
    eyes = [image((240, 0, 0), 512), image((0, 0, 240), 512)]
    files = [tmp_path / f'{k}.png' for k in range(2)]
    for path, img in zip(files, eyes):
        write_image(path, img)
    pair, out = tmp_path / 'pair.png', tmp_path / 'out.png'
    write_image(pair, np.hstack(eyes))
    opts = ['--dual', '--circle', '255.5', '255.5', '250', '--fov', '190']
    expected = None
    for inputs in ([*map(str, files), *opts], [str(pair), *opts],
                   [str(pair), '--rig', str(ROOT / 'examples' / 'dual.json')]):
        assert main(['stitch', *inputs, '--no-gains', '--width', '1024', '-o', str(out)]) == 0
        info = json.loads(capsys.readouterr().out)
        assert info['coverage'] == 1 and info['size'] == [1024, 512]
        pano = read_image(out)
        assert pano[256, 0, 0] > 230 and pano[256, 512, 2] > 230
        assert pano[256, 256, 0] > 50 and pano[256, 256, 2] > 50
        if expected is not None:
            assert np.array_equal(pano, expected)
        expected = pano


def test_rig_arbitrary_count_and_independent_models():
    shots = [Shot(image((100, 80, 60)), 80, 80, 72)] * 5
    lenses = ['STEREOGRAPHIC', 'EQUIDISTANCE', 'EQUISOLID', 'ORTHOGONAL', 'EQUIDISTANCE']
    angles = np.deg2rad([120, 150, 185, 120, 140])
    yaw = np.arange(5)*2*np.pi/5
    rotations = [[[np.cos(t), 0, np.sin(t)], [0, 1, 0], [-np.sin(t), 0, np.cos(t)]] for t in yaw]
    rig = rig_calibration(shots, lenses, angles, rotations)
    pano, info = render(shots, rig, width=401)
    assert pano.shape == (201, 402, 3) and pano[100].all() and len(info['gains']) == 5
    with pytest.raises(ValueError, match='rotation'):
        rig_calibration(shots, lenses, angles, [np.diag([-1, 1, 1])] * 5)


def test_bad_inputs(tmp_path, capsys):
    src = tmp_path / 'empty.png'
    out = tmp_path / 'none.png'
    write_image(src, np.zeros((200, 200, 3), 'uint8'))
    for args in [['stitch', str(src)], ['stitch', str(src), str(src)],
                 ['correct', str(src), '--circle', '100', '100', '-1'],
                 ['correct', str(src), '--circle', '100', '100', '90', '--lens', 'ORTHOGONAL', '--fov', '191'],
                 ['correct', str(src), '--scale', '0'], ['correct', str(tmp_path / 'missing.jpg')]]:
        assert main([*args, '-o', str(out)]) != 0
        assert 'Error:' in capsys.readouterr().err and not out.exists()
    assert main(['correct', str(src), '-o', str(src)]) != 0
    shot = Shot(read_image(src), 100, 100, 90)
    with pytest.raises(ValueError, match='SIFT'):
        calibrate([shot, shot])
    with pytest.raises(RuntimeError, match='not connected'):
        calibrate([shot, shot], feats=[{}, {}], pairs={})
    assert not _connected([(0, 1), (1, 2), (0, 2)], 4)
    assert _connected([(2, 3), (0, 1), (1, 2)], 4)


@pytest.mark.parametrize('group,count,minimum', [('1', 2, 0.65), ('8', 4, 0.80)])
def test_real_matching(group, count, minimum, tmp_path, capsys):
    folder = ROOT / 'ImagesForTest' / group
    paths = [str(p) for p in sorted(folder.iterdir())[:count]] if count == 2 else [str(folder)]
    out = tmp_path / 'result.png'
    assert main(['stitch', *paths, '--scale', '0.5', '--width', '600', '-o', str(out)]) == 0
    info = json.loads(capsys.readouterr().out)
    assert info['mode'] == 'matched' and len(info['views']) == count
    assert minimum < info['coverage'] < 0.97 and info['within_2px'] > 60
    assert read_image(out).shape == (300, 600, 3)
    if group == '8':
        assert all(v['method'] == 'partial-arcs' for v in info['views'])
