"""Run `python examples/quickstart.py` anywhere in a checkout. No C++ build needed."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'research' / 'improved'))

from fisheye import correct, prepare, read_image, write_image
from sphere_stitch import calibrate, render


def main():
    output = ROOT / 'build' / 'examples'
    output.mkdir(parents=True, exist_ok=True)

    # 1. Detect the circle in the first original photo. No threshold sliders.
    sample = ROOT / 'ImagesForTest' / '1' / '1.JPG'
    shot, info = prepare(read_image(sample))
    print('Centre x, y, radius in px:', info['circle'], info['method'])

    # 2. Unwrap one image. These lens settings are specific to this sample set.
    image = correct(shot, lens='EQUISOLID', fov=183, omega=90)
    write_image(output / 'single.png', image)

    # 3. Stitch the original photos, NOT the cylindrical outputs. Any connected
    # set of two or more views can be used. Set 8 has heavily cropped circles.
    for group in ('1', '8'):
        paths = sorted((ROOT / 'ImagesForTest' / group).glob('*'))
        frames = [prepare(read_image(p), scale=0.5)[0] for p in paths if p.suffix.lower() == '.jpg']
        cal = calibrate(frames, lens='EQUISOLID')
        pano, report = render(frames, cal, width=1200)
        write_image(output / f'group{group}.png', pano)
        print(f"Group {group}: FOV {cal['fov_deg']:.2f}°, coverage {report['coverage']:.2%}")
    print('Output:', output)


if __name__ == '__main__':
    main()
