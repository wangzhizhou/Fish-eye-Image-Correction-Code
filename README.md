# Fish-eye Image Correction Code

Detect the usable lens circle, unwrap a single fisheye, or stitch fisheye views into a 2:1 panorama. The **Python / Windows toolkit** includes a scriptable CLI and a desktop preview. The historical C++ application is preserved for comparison.

**[Windows x64 release](https://github.com/wangzhizhou/Fish-eye-Image-Correction-Code/releases)** · [Python examples](examples/) · [Projection math](docs/geometry.md) · [中文数学原理](docs/geometry.zh-CN.md) · [研究报告](research/REPORT.md)

中文快速上手：Windows 用户下载发行版中的 `fisheye-windows-x64.zip`，完整解压后按 [START.md](packaging/windows/START.md) 在 PowerShell 运行。其他平台可用下方 Python 命令，无需编译 C++ 或拉取 OpenCV 子模块。普通拼接适合固定视点的重叠照片；`--dual` 适合正立、背对背的双鱼眼，`--rig` 可逐镜头指定标定数据。未覆盖的区域保留黑色。

## 1.4 · Fisheye Studio / 图形界面

Windows: extract the portable ZIP and double-click `Studio.cmd`. Python 3.12 with Tk: install `examples/requirements.txt`, optionally `python -m pip install tkinterdnd2==0.7.0`, then run `python research/improved/fisheye.py gui`.

Open or drop a group of photos together. Choose Single (one corrected view), Matched (overlap), Auto (shared lens selection) or Dual (front/back). If native TkDND is unavailable use Open. Preview refreshes in the background. Export runs again at source resolution; panorama width does not affect Single. FOV is in degrees; blank means fitted in Matched and 180° in Single/Dual. Auto ignores manual FOV. Use the CLI for rig JSON. The optional Circle field takes original per-eye `CX CY R`. For `dual.png` from the release, use Dual, `190` and `255.5 255.5 250`.

Windows 完整解压后双击 `Studio.cmd`，或按上述 Python 命令运行。一次拖入或打开整组照片，选模式与融合方式，预览自动更新，点 Export 导出 PNG。部分 Tk 9 环境不支持拖放，请使用打开按钮。预览会缩小输入，导出时重新计算，参数可能略有不同。单图不使用拼接宽度与融合选项。

```sh
python research/improved/fisheye.py stitch ImagesForTest/8 --scale 0.5 --width 1200 --auto --blend multiband -o set8.png
```

`--auto` fits shared optics, not rig extrinsics. `--blend multiband` uses robust exposure, graph-cut seams and multiscale detail. Unlike default strip feathering it stores full warped views (width ≥64 and ≤40 million output pixels summed across cameras); lower width if memory is limited. Neither mode can guarantee removal of ghosting. [English and Chinese validation / 实验与局限](research/results/V14.md).

## Use the toolkit

### Windows x64, without installing Python or the OpenCV SDK

Extract the **whole** `fisheye-windows-x64.zip`, including `_internal`. Open PowerShell in the extracted `fisheye` directory. These commands run the CLI rather than Studio or the old GUI. Use your own photo paths:

```powershell
.\fisheye.exe --help
.\fisheye.exe detect "photo.jpg"
.\fisheye.exe correct "photo.jpg" --fov 183 -o single.png
.\fisheye.exe stitch "photos" --scale 0.5 -o panorama.png
```

See the [Windows guide](packaging/windows/START.md). The [build workflow](.github/workflows/windows.yml) tests the extracted archive on Windows. Binaries are unsigned; verify the release checksum.

### Python, with the sample images

Use Python 3.12 in a virtual environment. A normal clone is enough. From the repository root:

```sh
python -m pip install -r examples/requirements.txt
python examples/quickstart.py
python examples/dual.py
```

Look in `build/examples/` for a corrected image, the panoramas from sets 1 and 8, synthetic front and rear images, and a stitched dual-fisheye test grid. The scripts show the Python API. To run the same CLI as the Windows build:

```sh
python research/improved/fisheye.py detect ImagesForTest/1/1.JPG
python research/improved/fisheye.py correct ImagesForTest/1/1.JPG --lens EQUISOLID --fov 183 -o single.png
python research/improved/fisheye.py stitch ImagesForTest/1/1.JPG ImagesForTest/1/2.JPG --scale 0.5 -o pair.png
python research/improved/fisheye.py stitch ImagesForTest/8 --scale 0.5 --width 1200 -o cropped.png
python research/improved/fisheye.py stitch ImagesForTest/9 --scale 0.33 --width 1200 -o courtyard.png
python research/improved/fisheye.py stitch build/examples/front.png build/examples/back.png --dual --fov 190 --circle 255.5 255.5 250 -o dual.png
python research/improved/fisheye.py stitch build/examples/dual.png --rig examples/dual.json -o rig.png
```

### Choose the right mode

| Input | Command | Requirements |
|---|---|---|
| One circular photo | `detect` or `correct` | A visible rim or a manual `--circle CX CY R` for correction. A single cylindrical view covers at most the front hemisphere. |
| Two or more overlapping fisheyes | `stitch` | Pass ordered files or one input-only folder (sorted by filename). Equal sizes, shared focal length, fixed viewpoint, connected overlaps. No fixed four-image limit; matching all pairs costs O(N²). |
| Opposing front/back lenses | `stitch --dual` | Two upright images, or one even-width frame with front on the left and rear on the right. Assumes a 180° yaw between cameras; no feature matches required. |
| Known multi-camera calibration | `stitch --rig cameras.json` | One entry per view, in input order. Also accepts one side-by-side frame for two cameras. Replace the example [intrinsics and rotations](examples/dual.json) with your own. |

- `--fov` and `--omega` are **degrees**. The lens defaults to `EQUISOLID`; `EQUIDISTANCE`, `STEREOGRAPHIC` and `ORTHOGONAL` are also available. The `183` above is an estimate for the first sample set, not a universal setting. Single and dual modes default to 180°. Matched mode fits a shared focal length unless you give `--fov`, which fixes it using the mean circle radius.
- Use original, **per-eye** pixel coordinates for `--circle` and JSON, even with `--scale`. Reported circles refer to the resized input. `--scale` reduces memory and feature matching cost. Keep source dimensions and `--width` below 32767. The renderer works in strips.
- When radial detection is unreliable, the toolkit attempts a robust fit to separated visible arcs against a dark background. A very short arc cannot establish a reliable circle: give a known circle or rig instead. Cropped sensor boundaries and lens visibility both limit sampling and gain estimation. `--no-gains` disables exposure compensation.
- `coverage` in the JSON output is the fraction of panorama pixels receiving a sample. Missing regions stay black; moving objects, parallax and inaccurate calibration can still cause ghosting. This is not automatic dual-camera calibration or a way to recreate missing content. Output paths are overwritten. Run `stitch --help` for options.

## Research and tests

The project started as support for my paper **Correction of Single Circular Fisheye Image**, published in the Journal of Computer Applications, and grew into my Tianjin University graduation thesis **Research of Panoramic Roaming System Based on Fisheye Images**. Both originals, the slides and the demo are in [Paper/](Paper/). The [derivation](docs/geometry.md) explains where the historical code differs from the paper, including the inverse of `getPhi`. See [research/](research/) for the Python port, symbolic verification, synthetic truth and real-image comparisons, and [revision notes](research/PAPER_REVISION.md) for limitations and corrections.

```sh
python -m pip install -r research/requirements.txt
python -m pytest -q research/tests
```

The suite includes real two-view and cropped four-view stitching, a calibrated five-camera case, dual inputs and failure paths. Some comparisons require separate local C++ binaries; see [research/README.md](research/README.md). The original reports under `research/results/` are historical measurements, not guarantees for new inputs.

### Cross-platform build with CMake (macOS / Linux / Windows)

This is the **separate C++ path**. Install OpenCV development files (e.g. `brew install opencv@4`, `sudo apt-get install libopencv-dev` or `choco install opencv --version=4.10.0`). A Python wheel alone is not a C++ SDK. With CMake 3.20+:

```sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --config Release
ctest --test-dir build -C Release --output-on-failure
```

If needed, add `-DOpenCV_DIR=<directory containing OpenCVConfig.cmake>`. The historical `navigator` and `harness` require OpenCV 4.x; `improved_cli` builds with 4.x or 5.x and provides correction, mapping and viewer experiments, **not** the toolkit's `stitch` command. Its arguments use radians. See [CI](.github/workflows/ci.yml).

### Historical demo

The historical GUI (with safety fixes in 1.4; use tag v1.3.0 for the earlier C++ source) selects a circle on the first picture, applies Correction3, calls OpenCV Stitcher twice, then navigates the result. It has [known issues](research/REPORT.md#12-源码-bug-与风险清单); use the toolkit for new processing. [Slider settings](ImagesForTest/valid_params.txt) and the legacy `build.sh` (OpenCV source submodules required) / `run.sh` apply only to that demo.

[Demo video](https://www.youtube.com/watch?v=4rHV4EqkvDQ) · [Original](resources/1.JPG) · [Corrected](resources/corrected0.jpg) · [Viewer](resources/navigate.png)

![Original stitched panorama](resources/panorama.jpg)

## License

[MIT](LICENSE) for the software. Please check the applicable rights for the publications, photos and third-party dependencies separately.
