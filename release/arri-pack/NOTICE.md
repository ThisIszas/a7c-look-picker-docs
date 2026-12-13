# ARRI pack - sources, licences and modifications

`build_arri_pack.py` turns two independent ARRI sources into the display-domain
creative LUTs that the look_picker mod expects (see docs section 42.35).

## 1. arri-classic709 - ARRI Classic 709 (the K1S1 look)

- Source: `bheesma/V-Log-Alchemy`, `Luts/Arri/ARRI_LogC2Video_Classic709_VLog.cube`
- Licence: Apache-2.0 (`upstream/LICENSE-Apache-2.0-V-Log-Alchemy.txt`)
- The `.cube` is a V-Log / V-Gamut -> Rec.709 display LUT, so it is used as the far
  end of the creative composition: display -> linear -> V-Gamut -> V-Log -> ARRI
  Classic 709 -> Rec.709 -> sRGB.
- The `.cube` itself is **not** vendored here (third party LUT original).  Clone
  `https://github.com/bheesma/V-Log-Alchemy` and point `ARRI_LUT_PATH` at it.

## 2. arri-logc3 - ARRI LogC3 (EI 800) / ARRI Wide Gamut 3 -> Rec.709

- Computed from published formulas only, no third party LUT involved:
  - curve: ARRI, *ALEXA Log C Curve: Usage in VFX* (2017), LogC3 at EI 800;
  - gamut: ARRI Wide Gamut 3 primaries, D65;
  - tone curve: `T(x) = c*x^1.1/(x^1.1+d)` with 18% -> 0.43 signal and linear 16 -> 1,
    and a BT.1886 (gamma 2.4) display encode.
- The formula set and the tone curve follow `Dathinel/rodaje-camaras` (CC0-1.0,
  `upstream/LICENSE-CC0-1.0-rodaje-camaras.txt`), which derives its camera LUTs from
  the published manufacturer curves; the ARRI branch was ported to Python here.

## Modifications made by this project

1. Both looks are re-composed into the **display domain** the mod's packer fits
   (matrix + 96 point tone curve + 5x9x9 YCbCr residual grid), instead of staying
   log-to-display transforms.
2. The camera Rec.709 primaries are converted into the source gamut (V-Gamut or
   ARRI Wide Gamut 3) before the log encode, so no colour is interpreted in the
   wrong primaries.
3. A **0.45 pivot exposure calibration** keeps the overall exposure of the frame
   unchanged, and a **chroma cap** (1.55x input chroma) keeps saturated colours from
   blowing out.
4. The ARRI renders are converted from Rec.709 to the sRGB transfer function the
   camera display uses.

These are derivative works of Apache-2.0 and CC0-1.0 material and keep the original
attribution.  ARRI is not affiliated with this project; *ARRI*, *LogC*, *Alexa* and
*Classic 709* are trademarks of ARRI.
