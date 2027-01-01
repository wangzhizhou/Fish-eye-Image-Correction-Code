"""Generate two synthetic 190-degree views, then stitch from the supplied rig JSON."""
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'research' / 'improved'))

from fisheye import main as cli, write_image
from geometry import Camera


def main():
    out = ROOT / 'build' / 'examples'
    out.mkdir(parents=True, exist_ok=True)
    cam = Camera(255.5, 255.5, 250, 'EQUISOLID', np.deg2rad(190))
    v, u = np.indices((512, 512))
    rays, valid = cam.pixels_to_rays(u, v)
    eyes = []
    for name, orientation in [('front', [1, 1, 1]), ('back', [-1, 1, -1])]:
        # A continuous colour field with latitude and longitude grid lines.
        x, y, z = (rays * orientation).transpose(2, 0, 1)
        rgb = (127.5 * (1 + rays * orientation)).astype('uint8')
        lines = (np.abs(np.sin(12 * np.arctan2(x, z))) < 0.07) | (np.abs(np.sin(12 * np.arcsin(y))) < 0.07)
        rgb[lines] = 255
        rgb[~valid] = 0
        eyes.append(rgb[..., ::-1])
        write_image(out / f'{name}.png', eyes[-1])
    pair = out / 'dual.png'
    write_image(pair, np.hstack(eyes))
    return cli(['stitch', str(pair), '--rig', str(ROOT / 'examples' / 'dual.json'),
                '--width', '1024', '-o', str(out / 'dual-panorama.png')])


if __name__ == '__main__':
    sys.exit(main())
