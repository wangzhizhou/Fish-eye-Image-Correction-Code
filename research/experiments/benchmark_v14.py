"""Run from any directory; compare blends at identical pose, scale and output size."""
import json
from pathlib import Path
import sys
import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT/'research/improved'))
from fisheye import prepare, read_image, write_image
from quality import auto_calibrate
from sphere_stitch import render

out = ROOT/'build/v14'
out.mkdir(parents=True, exist_ok=True)
rows = []
for group in (1, 8):
    files = sorted(p for p in (ROOT/'ImagesForTest'/str(group)).iterdir() if p.suffix.lower()=='.jpg')
    shots = [prepare(read_image(p), scale=.5)[0] for p in files]
    cal = auto_calibrate(shots)
    row = {k:v for k,v in cal.items() if k != 'R'}
    row.update(group=group, opencv=cv2.__version__)
    for mode in ('feather', 'multiband'):
        image, info = render(shots, cal, width=1200, blend=mode)
        write_image(out/f'{group}-{mode}.png', image)
        row[mode] = dict(mad=info['overlap_mad_mean'], coverage=info['coverage'])
    print(row, flush=True)
    rows.append(row)
(ROOT/'research/results/metrics/v14.json').write_text(json.dumps(rows, indent=2)+'\n')
