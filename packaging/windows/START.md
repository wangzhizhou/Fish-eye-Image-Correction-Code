# Fish-eye Toolkit | Windows x64

Extract the **entire ZIP** to a writable folder. Keep `fisheye.exe` next to `_internal`. Open PowerShell there; double-click `Studio.cmd` or run `.\fisheye.exe gui` for desktop preview. Drop photos together, choose Matched, Auto, Single or Dual, then Export. Auto fits shared optics; multiband uses more RAM. No separate Python, OpenCV SDK or `opencv_world330.dll` is required. Use your own image paths instead of the placeholders below. Existing output files are replaced.

请完整解压，保留 `_internal` 目录，在解压后的 `fisheye` 文件夹打开 PowerShell。无需安装 Python、OpenCV 或旧版 DLL。双击 `Studio.cmd` 或运行 `.\fisheye.exe gui` 打开桌面版。一次打开或拖入整组照片，选择 Single 单张、Matched 多张、Auto 自标定或 Dual 双鱼眼。参数调整后自动预览，点击 Export 导出。Auto 忽略手填视场，multiband 融合需要更多内存。发行页示例 dual.png 请选 Dual，FOV 输入 190，Circle 输入 255.5 255.5 250。以下文件名请替换为实际路径；输出文件如已存在将被覆盖。

```powershell
.\fisheye.exe --help
.\fisheye.exe detect "photo.jpg"
.\fisheye.exe correct "photo.jpg" --lens EQUISOLID --fov 183 -o single.png
.\fisheye.exe stitch "photos" --scale 0.5 --width 2048 -o panorama.png
.\fisheye.exe stitch "front.jpg" "back.jpg" --dual --fov 190 -o pair.png
.\fisheye.exe stitch "side-by-side.jpg" --rig dual.json -o rig.png
.\fisheye.exe stitch --help
```

- `detect` reports the centre (x,y) and radius in pixels. Override with `--circle CX CY R` for `correct` or `stitch` if the rim isn't clear. 圆边不清晰可手动给出圆心和半径。
- `--fov` is the **full** lens angle in degrees. The values above are examples, not camera defaults. 视场参数是完整视场角，单位为度，示例值不通用。
- `stitch` expects overlapping images captured by rotation about a fixed viewpoint. Use an input-only folder. `--dual` assumes upright opposite cameras. For a calibrated setup edit `dual.json` first: its two 512×512 views are examples only. 普通拼接要求固定视点和重叠区域。双鱼眼相机若不是正立、严格背对背，请按实际标定修改 JSON；左右拼接图用每个半幅的局部坐标。
- Output is JSON. `coverage` is the fraction of pixels sampled, **not** a quality score. Missing areas remain black. 输出覆盖率不是质量分数，未拍到的区域保留黑色。

[English guide](docs/geometry.md) · [中文说明](docs/geometry.zh-CN.md) · [Source and issue tracker](https://github.com/wangzhizhou/Fish-eye-Image-Correction-Code)

`REVISION.txt` identifies the build. See `LICENSE` and `licenses/` for software and dependency notices. The bundle uses the CPU-only [OpenCV Python headless wheel](https://github.com/opencv/opencv-python), [NumPy](https://github.com/numpy/numpy), [SciPy](https://github.com/scipy/scipy), [CPython](https://github.com/python/cpython) and [PyInstaller](https://github.com/pyinstaller/pyinstaller). Release binaries are unsigned; verify SHA256 against the release before use. Do not download individual DLLs from third-party sites.
