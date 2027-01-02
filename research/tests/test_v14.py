import csv
from pathlib import Path
import sys
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'research/improved'))
from quality import undistort, auto_calibrate, robust_gains
from sphere_stitch import Shot, render, rig_calibration
from fisheye import main


@pytest.mark.parametrize('k', [-.08, 0, .08])
def test_radial_inverse(k):
    x = np.linspace(0, 1, 300)
    np.testing.assert_allclose(undistort(500*x*(1+k*x*x), 500, k), 500*x, atol=1e-9)


def test_robust_exposure():
    a = np.full((100, 100, 3), 80, np.uint8)
    b = a*2
    b[:30] = 18  # moving subject
    mask = np.ones(a.shape[:2], bool)
    g = robust_gains(3, [(None, [(a,mask,None), (b,mask,None)])])
    assert abs(g[0]/g[1]-2) < .03 and g[2] == 1


def test_seam_preserves_missing_data():
    shots = [Shot(np.full((120,120,3), c, np.uint8),60,60,55) for c in (90,120)]
    cal = rig_calibration(shots, ['EQUISOLID']*2, [np.pi]*2, [np.eye(3)]*2)
    pano, stats = render(shots, cal, 256, blend='multiband')
    assert .4 < stats['coverage'] < .5
    assert not pano[:,128].any() and pano[64,0].min() > 60
    with pytest.raises(ValueError):
        render(shots, cal, 10000, blend='multiband')


def test_recover_projection():
    # Two cameras see the same random rays after a known yaw. Equidistant sensor.
    from scipy.spatial.transform import Rotation
    xyz = np.random.default_rng(3).normal(size=(300,3))
    xyz[:,2] = np.abs(xyz[:,2]) + .1
    xyz /= np.linalg.norm(xyz, axis=1)[:,None]
    other = xyz @ Rotation.from_euler('y', 48, degrees=True).as_matrix()
    keep = other[:,2] > .05
    feats = [dict(p=310*np.arccos(v[keep,2]), a=np.arctan2(v[keep,1],v[keep,0])) for v in (xyz,other)]
    idx = np.arange(keep.sum())
    shots = [Shot(None,500,500,310*np.pi/2)]*2
    cal = auto_calibrate(shots, feats, {(0,1):np.column_stack((idx,idx))})
    assert cal['lens']=='EQUIDISTANCE' and abs(cal['f']-310)<.01
    assert abs(cal['radial_k']) < .001 and cal['validation_count'] == len(idx[::5])


def test_auto_rejects_manual_fov(tmp_path):
    assert main(['stitch','fake.jpg','--auto','--fov','180','-o',str(tmp_path/'x.jpg')]) == 1


def test_vals_recorded_n():
    for name in ('vals_E2_synthetic_sweeps.csv','vals_E3_real_images.csv'):
        with (ROOT/'research/results/metrics'/name).open() as f:
            rows = list(csv.DictReader(f))
        assert {r['N'] for r in rows if r['algo']=='improved'} == {'18'}
        assert all(int(r['pairs']) <= 2*int(r['N']) for r in rows)
