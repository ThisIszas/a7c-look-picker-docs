#!/usr/bin/env python3
"""MIT License — Independent Clean-Room ZVLOOK01 Bundle Packer & .cube Converter for Sony ILCE-7C.

Supports:
  1. `inspect <bundle.bin>`:
     Strictly validates ZVLOOK01 header, file CRC32, per-record CRC32, unique look_id,
     and all zvc_fl4.ko hardware parameter bounds.
  2. `pack --output <out.bin> <input1> ... <inputN>` (1..18 inputs):
     Packs 1-18 looks into a single ZVLOOK01 .bin ready for SD card /ZVC/.
     Each input may be:
       - path/to/look.zvelook[:CustomName]
       - path/to/lut.cube[:CustomName]
       - path/to/bundle.bin#slot[:CustomName]   (1-based slot index)
  3. `convert-cube --input <in.cube> --output <out.zvelook> [--id <id>] [--name <name>]`:
     Converts a standard 3D .cube LUT into a BIONZ X 4-pipeline recipe (.zvelook).
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import zlib
from pathlib import Path

SCHEMA = "zve10-look/1"
BUNDLE_MAGIC = b"ZVLOOK01"
BUNDLE_VERSION = 1
REC_SIZE = 2156
HDR_SIZE = 20
MIN_SLOTS = 1
MAX_SLOTS = 18
GRID_MASK = 0x007F7F7F

# Baseline 96-point Stock tone curve from MIT zvc_fl4.ko .rodata (STOCK_GAMMA).
STOCK_GAMMA96: tuple[int, ...] = (
    15, 30, 47, 63, 80, 97, 113, 129, 145, 160, 174, 188, 201, 214, 226, 239,
    250, 262, 273, 285, 296, 307, 318, 329, 340, 351, 361, 372, 383, 393, 403, 413,
    431, 448, 464, 479, 493, 506, 518, 531, 542, 554, 565, 577, 588, 599, 609, 620,
    640, 658, 675, 691, 706, 720, 734, 746, 758, 769, 779, 788, 797, 806, 814, 821,
    850, 877, 898, 914, 929, 942, 953, 961, 972, 982, 989, 996, 1003, 1009, 1016, 1023,
    1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023, 1023,
)


def _clamp_int(v: int, lo: int, hi: int) -> int:
    return lo if v < lo else (hi if v > hi else v)


def _clamp_float(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _s7_encode(d_y: int, d_cb: int, d_cr: int) -> int:
    def enc(x: int) -> int:
        x = _clamp_int(x, -63, 63)
        return x & 0x7F

    return (enc(d_cr) << 16) | (enc(d_cb) << 8) | enc(d_y)


def validate_recipe(obj: dict) -> dict:
    if obj.get("schema") != SCHEMA:
        raise ValueError(f"Unsupported schema {obj.get('schema')!r} (expected {SCHEMA!r})")
    look_id = obj.get("id")
    name = obj.get("name")
    if not isinstance(look_id, str) or not isinstance(name, str) or "\0" in look_id + name:
        raise ValueError("id and name must be strings without embedded NUL")
    look_id = look_id.strip()
    name = name.strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in look_id + name):
        raise ValueError("id and name must not contain ASCII control characters")
    if not (1 <= len(look_id.encode("utf-8")) <= 31):
        raise ValueError(f"id {look_id!r} must be 1..31 UTF-8 bytes")
    if not (1 <= len(name.encode("utf-8")) <= 63):
        raise ValueError(f"name {name!r} must be 1..63 UTF-8 bytes")

    rev = obj.get("revision", 1)
    if type(rev) is not int or not (1 <= rev <= 0xFFFFFFFF):
        raise ValueError("revision must be positive uint32")

    mat = obj.get("matrix")
    if not isinstance(mat, list) or len(mat) != 9 or not all(type(x) is int and -4096 <= x <= 4096 for x in mat):
        raise ValueError("matrix must be 9 int16 in [-4096, 4096]")

    coef = obj.get("coef")
    if not isinstance(coef, list) or len(coef) != 8:
        raise ValueError("coef must be 8 integers")
    for i, x in enumerate(coef):
        lo, hi = (-256, 255) if i < 4 else (0, 255)
        if type(x) is not int or not (lo <= x <= hi):
            raise ValueError(f"coef[{i}]={x} out of [{lo}, {hi}]")

    gamma = obj.get("gamma96")
    if not isinstance(gamma, list) or len(gamma) != 96:
        raise ValueError("gamma96 must have 96 integers")
    for i, v in enumerate(gamma):
        if type(v) is not int or not (0 <= v <= 1023):
            raise ValueError(f"gamma96[{i}]={v} out of [0, 1023]")
        if i > 0 and v < gamma[i - 1]:
            raise ValueError(f"gamma96 not monotonic at {i}: {v} < {gamma[i - 1]}")

    grid_enabled = obj.get("grid_enabled", False)
    if type(grid_enabled) is not bool:
        raise ValueError("grid_enabled must be bool")
    grid = obj.get("grid405")
    if grid is None:
        grid = [0] * 405
    if not isinstance(grid, list) or len(grid) != 405:
        raise ValueError("grid405 must have 405 uint32 entries")
    for i, w in enumerate(grid):
        if type(w) is not int or (w & ~GRID_MASK) != 0:
            raise ValueError(f"grid405[{i}]={w:#x} has invalid bits outside {GRID_MASK:#x}")

    return {
        "schema": SCHEMA,
        "id": look_id,
        "name": name,
        "revision": rev,
        "matrix": list(mat),
        "coef": list(coef),
        "gamma96": list(gamma),
        "grid_enabled": grid_enabled,
        "grid405": list(grid),
    }


def encode_record(recipe: dict) -> bytes:
    r = validate_recipe(recipe)
    id_bytes = r["id"].encode("utf-8").ljust(32, b"\0")
    name_bytes = r["name"].encode("utf-8").ljust(64, b"\0")
    hdr = struct.pack(
        "<32s64sIIII",
        id_bytes,
        name_bytes,
        r["revision"],
        1 if r["grid_enabled"] else 0,
        0,
        0xA00,
    )
    payload = (
        struct.pack("<9h2x", *r["matrix"])
        + struct.pack("<8h", *r["coef"])
        + struct.pack("<96I", *r["gamma96"])
        + struct.pack("<405I", *r["grid405"])
    )
    body = hdr + payload
    assert len(body) == REC_SIZE - 4
    rec_crc = zlib.crc32(body) & 0xFFFFFFFF
    return body + struct.pack("<I", rec_crc)


def decode_record(rec: bytes) -> dict:
    if len(rec) != REC_SIZE:
        raise ValueError(f"record size {len(rec)} != {REC_SIZE}")
    stored_crc, = struct.unpack_from("<I", rec, REC_SIZE - 4)
    calc_crc = zlib.crc32(rec[: REC_SIZE - 4]) & 0xFFFFFFFF
    if stored_crc != calc_crc:
        raise ValueError(f"record CRC32 mismatch: stored={stored_crc:#010x} calc={calc_crc:#010x}")
    id_raw, name_raw, rev, has_grid, _pad, _u108 = struct.unpack_from("<32s64sIIII", rec, 0)
    look_id = id_raw.split(b"\0", 1)[0].decode("utf-8")
    name = name_raw.split(b"\0", 1)[0].decode("utf-8")
    mat = list(struct.unpack_from("<9h", rec, 112))
    coef = list(struct.unpack_from("<8h", rec, 132))
    gamma = list(struct.unpack_from("<96I", rec, 148))
    grid = list(struct.unpack_from("<405I", rec, 532))
    return validate_recipe(
        {
            "schema": SCHEMA,
            "id": look_id,
            "name": name,
            "revision": rev,
            "grid_enabled": bool(has_grid),
            "matrix": mat,
            "coef": coef,
            "gamma96": gamma,
            "grid405": grid,
        }
    )


def pack_bundle(recipes: list[dict]) -> bytes:
    if not (MIN_SLOTS <= len(recipes) <= MAX_SLOTS):
        raise ValueError(f"bundle must contain {MIN_SLOTS}..{MAX_SLOTS} looks (got {len(recipes)})")
    seen_ids: set[str] = set()
    parts = [struct.pack("<8sIII", BUNDLE_MAGIC, BUNDLE_VERSION, len(recipes), REC_SIZE)]
    for idx, rec in enumerate(recipes, 1):
        norm = validate_recipe(rec)
        if norm["id"] in seen_ids:
            raise ValueError(f"duplicate look_id {norm['id']!r} at slot {idx}")
        seen_ids.add(norm["id"])
        parts.append(encode_record(norm))
    body = b"".join(parts)
    fcrc = zlib.crc32(body) & 0xFFFFFFFF
    return body + struct.pack("<I", fcrc)


def inspect_bundle(blob: bytes) -> dict:
    if len(blob) < HDR_SIZE + REC_SIZE + 4:
        raise ValueError(f"bundle too short: {len(blob)} bytes")
    magic, ver, count, rsz = struct.unpack_from("<8sIII", blob, 0)
    if magic != BUNDLE_MAGIC:
        raise ValueError(f"bad bundle magic: {magic!r}")
    if ver != BUNDLE_VERSION or rsz != REC_SIZE:
        raise ValueError(f"unsupported version={ver} rec_size={rsz}")
    if not (MIN_SLOTS <= count <= MAX_SLOTS):
        raise ValueError(f"slot count {count} outside 1..{MAX_SLOTS}")
    body_len = HDR_SIZE + count * REC_SIZE
    if len(blob) != body_len + 4:
        raise ValueError(f"bundle size mismatch: {len(blob)} != {body_len + 4}")
    stored_fcrc, = struct.unpack_from("<I", blob, body_len)
    calc_fcrc = zlib.crc32(blob[:body_len]) & 0xFFFFFFFF
    if stored_fcrc != calc_fcrc:
        raise ValueError(f"file CRC32 mismatch: stored={stored_fcrc:#010x} calc={calc_fcrc:#010x}")

    looks: list[dict] = []
    seen_ids: set[str] = set()
    for i in range(count):
        rec_bytes = blob[HDR_SIZE + i * REC_SIZE : HDR_SIZE + (i + 1) * REC_SIZE]
        rec = decode_record(rec_bytes)
        if rec["id"] in seen_ids:
            raise ValueError(f"duplicate look_id {rec['id']!r}")
        seen_ids.add(rec["id"])
        looks.append(rec)
    return {"version": ver, "count": count, "file_crc32": stored_fcrc, "looks": looks}


# ---- Pure-Python 3D .cube LUT parser & BIONZ X 4-pipeline fitter ----

def _solve_3x3(A: list[list[float]], b: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting for 3x3 linear system."""
    m = [A[r][:] + [b[r]] for r in range(3)]
    for col in range(3):
        piv = max(range(col, 3), key=lambda r: abs(m[r][col]))
        m[col], m[piv] = m[piv], m[col]
        if abs(m[col][col]) < 1e-12:
            return [1.0 if i == col else 0.0 for i in range(3)]
        inv = 1.0 / m[col][col]
        for j in range(col, 4):
            m[col][j] *= inv
        for r in range(3):
            if r == col:
                continue
            f = m[r][col]
            for j in range(col, 4):
                m[r][j] -= f * m[col][j]
    return [m[r][3] for r in range(3)]


def parse_cube(text: str) -> tuple[int, list[float], list[float], list[tuple[float, float, float]]]:
    size = 0
    dmin = [0.0, 0.0, 0.0]
    dmax = [1.0, 1.0, 1.0]
    title = None
    entries: list[tuple[float, float, float]] = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        toks = line.split()
        head = toks[0].upper()
        if head == "TITLE":
            title = line[5:].strip().strip('"')
            continue
        if head == "LUT_3D_SIZE":
            size = int(toks[1])
            continue
        if head == "LUT_1D_SIZE":
            raise ValueError("1D .cube LUTs are not supported; please export a 3D .cube LUT")
        if head == "DOMAIN_MIN" and len(toks) == 4:
            dmin = [float(toks[1]), float(toks[2]), float(toks[3])]
            continue
        if head == "DOMAIN_MAX" and len(toks) == 4:
            dmax = [float(toks[1]), float(toks[2]), float(toks[3])]
            continue
        if len(toks) == 3:
            try:
                entries.append((float(toks[0]), float(toks[1]), float(toks[2])))
                continue
            except ValueError:
                pass
    if size < 2:
        raise ValueError("Missing or invalid LUT_3D_SIZE in .cube file")
    if len(entries) != size * size * size:
        raise ValueError(f".cube entry count {len(entries)} != {size}^3 ({size**3})")
    return size, dmin, dmax, entries


def _eval_cube(
    size: int,
    dmin: list[float],
    dmax: list[float],
    entries: list[tuple[float, float, float]],
    r: float,
    g: float,
    b: float,
) -> tuple[float, float, float]:
    def norm(v: float, lo: float, hi: float) -> float:
        span = hi - lo if abs(hi - lo) > 1e-9 else 1.0
        return _clamp_float((v - lo) / span, 0.0, 1.0) * (size - 1)

    fr = norm(r, dmin[0], dmax[0])
    fg = norm(g, dmin[1], dmax[1])
    fb = norm(b, dmin[2], dmax[2])
    r0 = min(int(fr), size - 2)
    g0 = min(int(fg), size - 2)
    b0 = min(int(fb), size - 2)
    dr = fr - r0
    dg = fg - g0
    db = fb - b0

    def at(ri: int, gi: int, bi: int) -> tuple[float, float, float]:
        # .cube standard order: R fastest, then G, then B slowest.
        return entries[(bi * size + gi) * size + ri]

    out = [0.0, 0.0, 0.0]
    for c_idx in range(3):
        c000 = at(r0, g0, b0)[c_idx]
        c100 = at(r0 + 1, g0, b0)[c_idx]
        c010 = at(r0, g0 + 1, b0)[c_idx]
        c110 = at(r0 + 1, g0 + 1, b0)[c_idx]
        c001 = at(r0, g0, b0 + 1)[c_idx]
        c101 = at(r0 + 1, g0, b0 + 1)[c_idx]
        c011 = at(r0, g0 + 1, b0 + 1)[c_idx]
        c111 = at(r0 + 1, g0 + 1, b0 + 1)[c_idx]
        c00 = c000 * (1.0 - dr) + c100 * dr
        c10 = c010 * (1.0 - dr) + c110 * dr
        c01 = c001 * (1.0 - dr) + c101 * dr
        c11 = c011 * (1.0 - dr) + c111 * dr
        c0 = c00 * (1.0 - dg) + c10 * dg
        c1 = c01 * (1.0 - dg) + c11 * dg
        out[c_idx] = _clamp_float(c0 * (1.0 - db) + c1 * db, 0.0, 1.0)
    return out[0], out[1], out[2]


def _srgb_to_ycbcr(r: float, g: float, b: float) -> tuple[float, float, float]:
    y = 0.299 * r + 0.587 * g + 0.114 * b
    cb = -0.168736 * r - 0.331264 * g + 0.5 * b
    cr = 0.5 * r - 0.418688 * g - 0.081312 * b
    return y, cb, cr


def _ycbcr_to_srgb(y: float, cb: float, cr: float) -> tuple[float, float, float]:
    r = _clamp_float(y + 1.402 * cr, 0.0, 1.0)
    g = _clamp_float(y - 0.344136 * cb - 0.714136 * cr, 0.0, 1.0)
    b = _clamp_float(y + 1.772 * cb, 0.0, 1.0)
    return r, g, b


def convert_cube_to_recipe(cube_path: Path, look_id: str | None = None, name: str | None = None) -> dict:
    size, dmin, dmax, entries = parse_cube(cube_path.read_text(encoding="utf-8", errors="replace"))
    stem = cube_path.stem
    if not look_id:
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", stem).strip("-").lower() or "cube-look"
        look_id = slug[:31]
    if not name:
        name = stem[:31]

    # 1. Fit monotonic 96-point neutral tone curve anchored to STOCK_GAMMA96
    gamma96: list[int] = []
    prev = 0
    for s_val in STOCK_GAMMA96:
        t = s_val / 1023.0
        ro, go, bo = _eval_cube(size, dmin, dmax, entries, t, t, t)
        luma = 0.2126 * ro + 0.7152 * go + 0.0722 * bo
        g_int = _clamp_int(int(round(luma * 1023.0)), prev, 1023)
        gamma96.append(g_int)
        prev = g_int

    # 2. Fit 3x3 color matrix over 4x4x4 interior RGB lattice (least-squares with mild ridge)
    xtx = [[0.0, 0.0, 0.0] for _ in range(3)]
    xty = [[0.0, 0.0, 0.0] for _ in range(3)]
    pts = [0.15, 0.38, 0.62, 0.85]
    for r in pts:
        for g in pts:
            for b in pts:
                vec = (r, g, b)
                ro, go, bo = _eval_cube(size, dmin, dmax, entries, r, g, b)
                # Remove neutral tone curve shift so matrix captures color/saturation transfer
                luma_in = 0.2126 * r + 0.7152 * g + 0.0722 * b
                rn, gn, bn = _eval_cube(size, dmin, dmax, entries, luma_in, luma_in, luma_in)
                luma_n = 0.2126 * rn + 0.7152 * gn + 0.0722 * bn
                scale = (luma_in / luma_n) if luma_n > 1e-4 else 1.0
                tgt = (_clamp_float(ro * scale), _clamp_float(go * scale), _clamp_float(bo * scale))
                for i in range(3):
                    for j in range(3):
                        xtx[i][j] += vec[i] * vec[j]
                    for ch in range(3):
                        xty[ch][i] += vec[i] * tgt[ch]
    for i in range(3):
        xtx[i][i] += 1e-3

    mat_f = [_solve_3x3(xtx, xty[ch]) for ch in range(3)]
    matrix: list[int] = []
    for row in mat_f:
        rsum = sum(row)
        norm_scale = 1024.0 / rsum if abs(rsum) > 1e-3 else 1024.0
        vals = [_clamp_int(int(round(v * norm_scale)), -4096, 4096) for v in row]
        # Adjust diagonal so row sum hits ~1024
        matrix.extend(vals)

    # 3. Neutral Sony chroma coefficients (matrix + 3D grid represent hue/saturation shifts)
    coef = [0, 0, 0, 0, 128, 128, 128, 128]

    # 4. Fit 5x9x9 Y/Cb/Cr residual color grid (405 entries)
    grid405: list[int] = []
    has_nonzero_grid = False
    for yi in range(5):
        y_in = yi * 0.25
        for cbi in range(-4, 5):
            cb_in = cbi * 0.10
            for cri in range(-4, 5):
                cr_in = cri * 0.10
                r_in, g_in, b_in = _ycbcr_to_srgb(y_in, cb_in, cr_in)
                ro, go, bo = _eval_cube(size, dmin, dmax, entries, r_in, g_in, b_in)
                # Predicted matrix RGB output
                pm_r = _clamp_float((matrix[0] * r_in + matrix[1] * g_in + matrix[2] * b_in) / 1024.0)
                pm_g = _clamp_float((matrix[3] * r_in + matrix[4] * g_in + matrix[5] * b_in) / 1024.0)
                pm_b = _clamp_float((matrix[6] * r_in + matrix[7] * g_in + matrix[8] * b_in) / 1024.0)
                y_tgt, cb_tgt, cr_tgt = _srgb_to_ycbcr(ro, go, bo)
                y_mat, cb_mat, cr_mat = _srgb_to_ycbcr(pm_r, pm_g, pm_b)
                dy = _clamp_int(int(round((y_tgt - y_mat) * 64.0)), -63, 63)
                dcb = _clamp_int(int(round((cb_tgt - cb_mat) * 127.0)), -63, 63)
                dcr = _clamp_int(int(round((cr_tgt - cr_mat) * 127.0)), -63, 63)
                word = _s7_encode(dy, dcb, dcr)
                if word != 0:
                    has_nonzero_grid = True
                grid405.append(word)

    return validate_recipe(
        {
            "schema": SCHEMA,
            "id": look_id,
            "name": name,
            "revision": 1,
            "matrix": matrix,
            "coef": coef,
            "gamma96": gamma96,
            "grid_enabled": has_nonzero_grid,
            "grid405": grid405,
        }
    )


def load_input_spec(spec: str) -> dict:
    # Syntax: <path>[#<1based_slot>][:<CustomName>]
    custom_name = None
    base_spec = spec
    # Split optional :CustomName only after drive letter (e.g. C:\...)
    colon_idx = spec.rfind(":")
    if colon_idx > 1:
        base_spec = spec[:colon_idx]
        custom_name = spec[colon_idx + 1 :].strip()

    if "#" in base_spec:
        path_str, slot_str = base_spec.rsplit("#", 1)
        slot = int(slot_str)
        info = inspect_bundle(Path(path_str).read_bytes())
        if not (1 <= slot <= info["count"]):
            raise ValueError(f"slot {slot} out of 1..{info['count']} in {path_str}")
        rec = dict(info["looks"][slot - 1])
    else:
        p = Path(base_spec)
        if p.suffix.lower() == ".cube":
            rec = convert_cube_to_recipe(p, name=custom_name)
        elif p.suffix.lower() == ".bin":
            raise ValueError(f"Bundle input {base_spec!r} requires '#<slot>' (e.g. default-18.bin#13)")
        else:
            rec = validate_recipe(json.loads(p.read_text(encoding="utf-8")))

    if custom_name:
        rec["name"] = custom_name
    return validate_recipe(rec)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Sony ILCE-7C ZVLOOK01 LUT bundle packer & .cube converter (MIT)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp_ins = sub.add_parser("inspect", help="Inspect and strictly validate a ZVLOOK01 .bin bundle")
    sp_ins.add_argument("bundle", type=Path)

    sp_pack = sub.add_parser("pack", help="Pack 1..18 recipes/.cube/bundle#slot into a ZVLOOK01 .bin")
    sp_pack.add_argument("--output", "-o", type=Path, required=True)
    sp_pack.add_argument("inputs", nargs="+")

    sp_cube = sub.add_parser("convert-cube", help="Convert a 3D .cube LUT into a .zvelook JSON recipe")
    sp_cube.add_argument("--input", "-i", type=Path, required=True)
    sp_cube.add_argument("--output", "-o", type=Path, required=True)
    sp_cube.add_argument("--id", default=None)
    sp_cube.add_argument("--name", default=None)

    args = ap.parse_args(argv)
    if args.cmd == "inspect":
        info = inspect_bundle(args.bundle.read_bytes())
        print(f"ZVLOOK01 v{info['version']} count={info['count']} file_crc32={info['file_crc32']:#010x}")
        for idx, lk in enumerate(info["looks"], 1):
            print(f"  {idx:02d}  id={lk['id']:<18s} grid={int(lk['grid_enabled'])} name={lk['name']}")
        return 0

    if args.cmd == "pack":
        recipes = [load_input_spec(s) for s in args.inputs]
        blob = pack_bundle(recipes)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(blob)
        fcrc = zlib.crc32(blob[:-4]) & 0xFFFFFFFF
        print(f"Wrote {args.output} ({len(blob)} bytes, count={len(recipes)}, crc32={fcrc:#010x})")
        return 0

    if args.cmd == "convert-cube":
        recipe = convert_cube_to_recipe(args.input, look_id=args.id, name=args.name)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(recipe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Converted {args.input} -> {args.output} (id={recipe['id']}, name={recipe['name']})")
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
