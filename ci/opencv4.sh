#!/usr/bin/env bash
# Same OpenCV 4.10.0 commit as opencv/main. No extra modules, FFmpeg or Python bindings.
set -euo pipefail
prefix=${1:?usage: bash ci/opencv4.sh /absolute/install/prefix}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
rev=71d3237a093b60a27601c20e9ee6c3e52154e8b1
curl -fsSL --retry 3 "https://codeload.github.com/opencv/opencv/tar.gz/$rev" | tar -xz -C "$work"
cmake -S "$work/opencv-$rev" -B "$work/build" \
  -DCMAKE_INSTALL_PREFIX="$prefix" -DCMAKE_POLICY_VERSION_MINIMUM=3.5 \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_LIST=core,imgproc,imgcodecs,highgui,stitching \
  -DBUILD_opencv_videoio=OFF -DBUILD_opencv_apps=OFF -DBUILD_TESTS=OFF -DBUILD_PERF_TESTS=OFF \
  -DWITH_FFMPEG=OFF -DWITH_OPENEXR=OFF -DWITH_TIFF=OFF -DWITH_WEBP=OFF -DWITH_OPENJPEG=OFF \
  -DWITH_LAPACK=OFF -DWITH_EIGEN=OFF -DWITH_ITT=OFF -DWITH_OPENCL=OFF \
  -DBUILD_JPEG=ON -DBUILD_PNG=ON -DBUILD_ZLIB=ON
cmake --build "$work/build" --parallel 4 --target install
