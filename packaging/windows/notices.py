"""Gather the installed wheel notices, including bundled BLAS and OpenCV dependencies."""
import importlib.metadata as metadata
from pathlib import Path
import shutil
import sys

out = Path(sys.argv[1]) / 'licenses'
out.mkdir(parents=True)
shutil.copyfile(Path(sys.base_prefix) / 'LICENSE.txt', out / 'Python.txt')
for name in ('numpy', 'scipy', 'opencv-python-headless', 'pyinstaller', 'tkinterdnd2'):
    dist = metadata.distribution(name)
    folder = out / f'{name}-{dist.version}'
    folder.mkdir()
    for file in dist.files:
        if file.name.upper().startswith(('LICENSE', 'COPYING', 'NOTICE')) and file.suffix != '.pyc':
            # Wheel paths can be relative to site-packages; flatten rather than recreate them.
            shutil.copyfile(dist.locate_file(file), folder / str(file).replace('/', '_'))
    if not any(folder.iterdir()):
        raise RuntimeError(f'Missing license for {name}')
