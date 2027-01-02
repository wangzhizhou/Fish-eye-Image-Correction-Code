# From a cylinder pixel back to the fisheye

[中文](geometry.zh-CN.md) · [Repository](https://github.com/wangzhizhou/Fish-eye-Image-Correction-Code) · Questions [#3](https://github.com/wangzhizhou/Fish-eye-Image-Correction-Code/issues/3), [#4](https://github.com/wangzhizhou/Fish-eye-Image-Correction-Code/issues/4), [#11](https://github.com/wangzhizhou/Fish-eye-Image-Correction-Code/issues/11)

This is a derivation and implementation guide, not a translation of the paper. The reference is Zhang Jun, Wang Zhizhou and Yang Zhengling, 《单幅圆形鱼眼图像的校正》, Journal of Computer Applications 35(5), 1444–1448 (2015), Eqs. (12)–(17). See also `research/REPORT.md` §§5–8 and `research/PAPER_REVISION.md` J5–J10. The improved implementation is separate from the historical `program/`.

## 1. Four quantities that should not be confused

- `(i,j)` is an **output** pixel (column, row). `(u,v)` is a pixel in the **input** photo. Coordinates are zero-based; y increases down the image.
- Camera rays use x right, y up, z forward. `φ` is colatitude measured from +y; geographic latitude `ψ = π/2 − φ`. For the front hemisphere `0 ≤ λ ≤ π`. The forward direction is `φ = λ = π/2`.
- `θ` is the angle of a ray to the optical axis +z. `F` is the **full** field of view across the image circle. It is not the LCCP parameter `ω`.
- All equations use radians. The Python CLI and rig JSON use **degrees** (`--fov`, `--omega`); the research C++ CLI uses **radians** (`fov=`, `lat=lccp:`).

Inverse sampling starts from each output pixel, reconstructs a ray, and samples a continuous input location. It avoids holes caused by rounding forward-mapped input pixels onto an output grid. It cannot recover missing rays.

## 2. Why does `getPhi` solve that equation?

For `ω = π/2`, a meridian is a unit circle. Draw a line from `(-1,0)` through `(cos ψ, sin ψ)` to the tangent at `x = 1`. The run is 2, so the **signed** height above the equator is

```text
s = 2 sin ψ / (1 + cos ψ) = 2 tan(ψ/2) = 2 cos φ / (1 + sin φ).
```

The top is `s=2` and the bottom `s=−2`. The old C++ `l` is measured **down from the top**, not from the equator as the unsigned length in the paper: `l = 2 − s = 4j/H`. Away from the equator,

```text
1 − l/2 = cos φ / (1 + sin φ) = (1 − sin φ) / cos φ
⇒ (l/2 − 1) cos φ − sin φ + 1 = 0.
```

The last equation admits `φ=π/2` for **every** `l`, whereas the geometry admits it only at `l=2`. At that row the historical bisection returns ~1.58307 instead of π/2. Invert the height directly (Braun stereographic cylindrical case):

```text
φ = π/2 − 2 atan((2 − l)/2) = 2 atan2(l, 4 − l),   0 ≤ l ≤ 4.
```

Check: `l = 0, 2, 4` gives `0, π/2, π`. The original `Correction3` applies this function to **both** `4j/H` and `4i/W`. Equation (17) instead uses **linear longitude** (`λ = π i/W` at 180°), as does `Correction4`. The new single-view command defaults to linear longitude, LCCP latitude and **pixel centres** `(i+½,j+½)`, so its pixels won't match the legacy JPEG exactly.

## 3. General LCCP inverse

Let `a=|ψ|/2`. In the paper's triangle the chord has length `2 sin a` and the angle at the tangent point is `a`. The sine rule yields the signed height and its pole value:

```text
s = sign(ψ) · 2 sin ω sin a / sin(ω+a)
h = 2 sin ω / (sin ω + cos ω),         0 < ω < 3π/4.
```

Expand `sin(ω+a)`. Then `|s| sin ω cos a = (2 sin ω − |s| cos ω) sin a`. For a full hemisphere:

```text
s = h · (1 − 2(j+½)/H)
ψ = sign(s) · 2 atan2(|s| sin ω, 2 sin ω − |s| cos ω)
φ = π/2 − ψ,     λ = π(i+½)/W.
```

For narrower lenses use `b=min(π/2,F/2)`, replace `h` by the height at `ψ=b`, and take `λ=π/2 + b(2(i+½)/W−1)`. The rectangle still needs an angular validity mask. See `research/improved/geometry.py` (`Axis`, `Output`).

## 4. From a ray to the sensor, including fields wider than 180°

```text
(x,y,z) = (−sin φ cos λ, cos φ, sin φ sin λ)
θ = acos(clamp(z,−1,1)),   α = atan2(y,x)
p = f g(θ),     f = R/g(F/2)
u = cx + p cos α,     v = cy − p sin α
```

At `θ=0` sample the centre directly. To go in reverse, use `p=hypot(u−cx,cy−v)`, `α=atan2(cy−v,u−cx)` and `θ=g⁻¹(p/f)`. The ray is `(sin θ cos α, sin θ sin α, cos θ)`.

| Lens | g(θ) | g⁻¹(t) |
|---|---|---|
| `EQUIDISTANCE` | θ | t |
| `EQUISOLID` | 2 sin(θ/2) | 2 asin(t/2) |
| `STEREOGRAPHIC` | 2 tan(θ/2) | 2 atan(t/2) |
| `ORTHOGONAL` | sin θ | asin(t), **front only** |

`R` is the radius of the lens circle, even when cropped, not necessarily half the image width. At `F=190°` the rim sees `θ=95°`, so `z<0` is physically possible. Do not compress that to 90°. At 160° the rim stops at 80°. Reject rays outside the lens **and** coordinates outside the sensor. For orthographic lenses explicitly reject rear rays because `sin θ = sin(π−θ)`. The single-image canvas shows at most the front hemisphere; use spherical stitching for the rear overlap. Lens choice and FOV must be calibrated, not inferred from circle detection alone.

## 5. Two views and beyond

`stitch` aligns overlapping views with SIFT, mutual matches, rotation RANSAC and joint refinement. All views must form a connected graph and share a focal length in pixels. Two overlapping views can produce a **partial** panorama. Extra images need overlap with the graph, not necessarily the first photo. Matching all pairs costs O(N²). Pure rotation is assumed; parallax or moving objects may cause ghosts.

For opposing fisheyes with known geometry use `--dual` or `--rig`, not feature matching. Two exactly 180° opposite lenses have no overlap area. `--dual` assumes upright front and rear views with the same model and FOV. A single input is split left/right into equal halves; supply each centre in **local** coordinates. `--rig` takes an ordered JSON array, one object per lens: `circle: [cx,cy,R]` in unscaled pixels, `lens`, `fov` in degrees and a proper 3×3 rotation `R` taking camera column vectors **into the rig**. The example `dual.json` models two 512×512 eyes; replace it with real calibration. For a rig ray `d`, sample camera `k` along `R_kᵀ d`. This supports distinct intrinsics and orientations, not translations or automatic rig calibration.

The 2:1 output starts at +z, advances toward +x and has +y at the top in rig coordinates. Validity and feather weights are computed per ray, not from pixel brightness. The renderer divides the weighted colour sum by the sum of valid weights. Zero weight stays black; `coverage` is the valid fraction of **output pixels**, not solid angle or a seam-quality score. See `research/improved/sphere_stitch.py` and `research/tests/test_toolkit.py`.
