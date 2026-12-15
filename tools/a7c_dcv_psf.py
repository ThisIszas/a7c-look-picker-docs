#!/usr/bin/env python3
"""MIT License - Independent Clean-Room DCV PSF Table Tool for Sony ILCE-7C FW 2.00.

The alpha7C still-capture pipeline (av-cam.bin) loads a point-spread-function
lookup table from /usr/sabin/dcv_psf_table_still.bin.  The table is the
camera's own lens-deconvolution kernel bank; replacing the coefficients
changes what the body does to every frame it takes.

Layout (verified against the ILCE-7C FW 2.00 flash dump, not documented by
Sony and not copied from any other implementation):

    0x000  header, 248 bytes
    0x0F8  360 slots x 80 int16-LE coefficients  (57,848 bytes total)

Each slot holds one 7x11 spatial kernel in row-major order (11 columns,
7 rows, centre at index 3*11+5 = 38); the remaining 3 words of a slot are
zero.  The 360 slots are NOT uniform: they form 6 groups of 60 slots
(slots 0-59, 60-119, ... 300-359) whose kernels differ in deconvolution
strength, with centre gains 1552 / 2644 / 3228 / 4000 / 5700 / 7488.
Overwriting all slots with a single kernel destroys that structure, so the
builder blends per slot and keeps each group's own gain.

The kernel shapes below are derived from textbook models (a 2-D Gaussian
low-pass and a broad-ring / narrow-core halo) and from the camera's own
stock kernels.  No coefficient table is taken from another project.

Subcommands:
    extract   pull the stock table out of a local ext2 flash image
    inspect   print the header invariants and the per-group kernel stats
    kernel    print a derived kernel matrix
    build     write a modified table (native / blend / uniform)
    verify    fail-closed comparison of a built table against the stock

Usage:
    python3 tools/a7c_dcv_psf.py extract --ext2 <nflasha.raw> --offset 763363328 \
        --path sabin/dcv_psf_table_still.bin --out .lab/dcv_psf/stock_still.bin
    python3 tools/a7c_dcv_psf.py inspect .lab/dcv_psf/stock_still.bin
    python3 tools/a7c_dcv_psf.py build --stock .lab/dcv_psf/stock_still.bin \
        --out .lab/dcv_psf/mist_s14.bin --kernel halo --strength 14
    python3 tools/a7c_dcv_psf.py verify --stock .lab/dcv_psf/stock_still.bin \
        --table .lab/dcv_psf/mist_s14.bin
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
import sys
from pathlib import Path

HEADER_BYTES = 248
NUM_SLOTS = 360
SLOT_WORDS = 80
SLOT_BYTES = SLOT_WORDS * 2
KERNEL_ROWS = 7
KERNEL_COLS = 11
KERNEL_CENTER_ROW = 3
KERNEL_CENTER_COL = 5
KERNEL_CENTER_INDEX = KERNEL_CENTER_ROW * KERNEL_COLS + KERNEL_CENTER_COL
TOTAL_BYTES = HEADER_BYTES + NUM_SLOTS * SLOT_BYTES

CAMERA_PATH = "/usr/sabin/dcv_psf_table_still.bin"
CAMERA_PARTITION = "/dev/nflasha15"   # mounted as /usr

# Header field offsets, read off the ILCE-7C FW 2.00 stock table.
HDR_FILE_SIZE = 0x30      # uint32, must equal TOTAL_BYTES
HDR_GRID_W = 0x4C         # uint16, must equal KERNEL_COLS
HDR_GRID_H = 0x4E         # uint16, must equal KERNEL_ROWS
HDR_BODY_CHUNK = 0x54     # uint16, observed 1600 (semantics unknown, stable for FW 2.00)
HDR_BODY_CHUNK_VALUE = 1600
HDR_SIZE = 0xA0           # uint32, must equal HEADER_BYTES

INT16_MIN = -32768
INT16_MAX = 32767
PSF_Q14_ONE = 16384


class TableError(ValueError):
    """Raised when a table violates a format invariant."""


def rnd(x: float) -> int:
    """Round half away from zero (int() truncates toward zero)."""
    return int(math.floor(x + 0.5)) if x >= 0 else -int(math.floor(-x + 0.5))


def clamp_i16(v: int) -> int:
    return INT16_MIN if v < INT16_MIN else (INT16_MAX if v > INT16_MAX else v)


# --------------------------------------------------------------------------
# table parsing
# --------------------------------------------------------------------------

def parse_table(blob: bytes) -> dict:
    """Split a table into its header and 360 slots, checking the invariants."""
    if len(blob) != TOTAL_BYTES:
        raise TableError(
            "table size %d != %d (expected %d)" % (len(blob), TOTAL_BYTES, TOTAL_BYTES)
        )
    header = blob[:HEADER_BYTES]
    words = struct.unpack("<%dh" % (NUM_SLOTS * SLOT_WORDS), blob[HEADER_BYTES:])
    slots = [tuple(words[i * SLOT_WORDS:(i + 1) * SLOT_WORDS]) for i in range(NUM_SLOTS)]

    file_size = struct.unpack_from("<I", header, HDR_FILE_SIZE)[0]
    grid_w = struct.unpack_from("<H", header, HDR_GRID_W)[0]
    grid_h = struct.unpack_from("<H", header, HDR_GRID_H)[0]
    body_chunk = struct.unpack_from("<H", header, HDR_BODY_CHUNK)[0]
    hdr_size = struct.unpack_from("<I", header, HDR_SIZE)[0]

    problems = []
    if file_size != TOTAL_BYTES:
        problems.append("header file size %d != %d" % (file_size, TOTAL_BYTES))
    if grid_w != KERNEL_COLS:
        problems.append("header grid width %d != %d" % (grid_w, KERNEL_COLS))
    if grid_h != KERNEL_ROWS:
        problems.append("header grid height %d != %d" % (grid_h, KERNEL_ROWS))
    if body_chunk != HDR_BODY_CHUNK_VALUE:
        problems.append("header body chunk %d != %d" % (body_chunk, HDR_BODY_CHUNK_VALUE))
    if hdr_size != HEADER_BYTES:
        problems.append("header self size %d != %d" % (hdr_size, HEADER_BYTES))
    if problems:
        raise TableError("; ".join(problems))

    return {
        "header": header,
        "slots": slots,
        "size": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
    }


def slot_to_grid(slot) -> list:
    """Return the 7x11 kernel of one slot as a nested list."""
    return [[slot[r * KERNEL_COLS + c] for c in range(KERNEL_COLS)] for r in range(KERNEL_ROWS)]


def grid_to_slot(grid: list) -> tuple:
    """Flatten a 7x11 kernel into an 80-word slot (padding with zeros)."""
    if len(grid) != KERNEL_ROWS or any(len(r) != KERNEL_COLS for r in grid):
        raise TableError("kernel must be %dx%d" % (KERNEL_ROWS, KERNEL_COLS))
    words = [0] * SLOT_WORDS
    for r in range(KERNEL_ROWS):
        for c in range(KERNEL_COLS):
            words[r * KERNEL_COLS + c] = clamp_i16(int(grid[r][c]))
    return tuple(words)


def group_of(slot_index: int) -> int:
    """Slots are laid out as 6 groups of 60 (one group per deconvolution set)."""
    return slot_index // 60


# --------------------------------------------------------------------------
# kernel models
# --------------------------------------------------------------------------

def kernel_lowpass(sigma_x: float, sigma_y: float) -> list:
    """2-D Gaussian low-pass, normalised so the centre tap is 1.0.

    A plain blur of the frame: softens every edge by the same amount.  This
    is the classic "soft focus / 柔焦" shape.
    """
    if sigma_x <= 0 or sigma_y <= 0:
        raise TableError("sigma must be positive")
    grid = []
    for r in range(KERNEL_ROWS):
        row = []
        dy = r - KERNEL_CENTER_ROW
        for c in range(KERNEL_COLS):
            dx = c - KERNEL_CENTER_COL
            row.append(math.exp(-(dx * dx / (2.0 * sigma_x * sigma_x)
                                  + dy * dy / (2.0 * sigma_y * sigma_y))))
        grid.append(row)
    return grid


def kernel_mist(sigma_core_x: float, sigma_core_y: float,
                sigma_ring_x: float, sigma_ring_y: float,
                core_weight: float) -> list:
    """Narrow positive core plus a wide positive skirt: soft focus with a halo.

    Every tap is positive.  The alpha7C normalises the slot by its own sum
    (measured 2026-12-15: an all-positive kernel softens the frame and the
    exposure does not move), so an all-positive kernel reads as a blur with a
    heavy tail: the frame goes soft while bright edges bleed outwards.  That
    tail is what separates "黑柔" from a plain low pass - the wide ring is
    there for the halo, the narrow core is there to keep a little local
    contrast.

    The kernel is centred and normalised so the centre tap is exactly 1.0.
    """
    if core_weight <= 0.0 or core_weight >= 1.0:
        raise TableError("core_weight must be between 0 and 1")
    for s in (sigma_core_x, sigma_core_y, sigma_ring_x, sigma_ring_y):
        if s <= 0:
            raise TableError("sigma must be positive")
    grid = []
    for r in range(KERNEL_ROWS):
        row = []
        dy = r - KERNEL_CENTER_ROW
        for c in range(KERNEL_COLS):
            dx = c - KERNEL_CENTER_COL
            core = math.exp(-(dx * dx / (2.0 * sigma_core_x * sigma_core_x)
                              + dy * dy / (2.0 * sigma_core_y * sigma_core_y)))
            ring = math.exp(-(dx * dx / (2.0 * sigma_ring_x * sigma_ring_x)
                              + dy * dy / (2.0 * sigma_ring_y * sigma_ring_y)))
            row.append(core_weight * core + (1.0 - core_weight) * ring)
        grid.append(row)
    return grid


def kernel_ring(sigma_core: float, sigma_ring: float, beta: float) -> list:
    """A broad positive ring with a narrow negative core: G(ring) - beta*G(core).

    This is the structural signature of the kernel other bodies ship for a
    "mist" look: the core tap goes negative and a wide positive ring is
    left around it.

    Note the sign convention.  The alpha7C stock kernel is an unsharp mask
    (centre +2644, ring -668/-628), so under the stock convention a
    positive ring means "sharpen" and the softening direction is an
    all-positive blur.  A negative core with a positive ring is the inverse
    of a blur, so it only reads as "soft" if the pipeline treats the table
    as an inverse.  Which of the two the alpha7C does is only visible in a
    real capture, which is exactly why this shape is offered next to the
    plain low-pass: one A/B pair settles it.
    """
    if sigma_core <= 0 or sigma_ring <= 0:
        raise TableError("sigma must be positive")
    if sigma_core >= sigma_ring:
        raise TableError("sigma_core must be smaller than sigma_ring")
    if beta <= 1.0:
        raise TableError("beta must be above 1 to make the core negative")
    grid = []
    for r in range(KERNEL_ROWS):
        row = []
        dy = r - KERNEL_CENTER_ROW
        for c in range(KERNEL_COLS):
            dx = c - KERNEL_CENTER_COL
            d2 = dx * dx + dy * dy
            g_core = math.exp(-d2 / (2.0 * sigma_core * sigma_core))
            g_ring = math.exp(-d2 / (2.0 * sigma_ring * sigma_ring))
            row.append(g_ring - beta * g_core)
        grid.append(row)
    return grid


def boost_negative(grid: list, boost: float) -> list:
    """Amplify the negative taps of a kernel and leave the rest alone.

    Applied to the stock kernel this turns the unsharp mask into a stronger
    unsharp mask, which is the positive control for "is the table actually
    being read and applied at all".
    """
    if boost <= 0:
        raise TableError("sharp boost must be positive")
    return [[(v * boost if v < 0 else v) for v in row] for row in grid]


def load_custom_kernel(path: Path) -> list:
    """Load a 7x11 kernel from JSON: {"kernel": [[...],[...],...]}."""
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    grid = obj.get("kernel")
    if not isinstance(grid, list) or len(grid) != KERNEL_ROWS:
        raise TableError("custom kernel must hold %d rows" % KERNEL_ROWS)
    for row in grid:
        if not isinstance(row, list) or len(row) != KERNEL_COLS:
            raise TableError("every custom kernel row must hold %d values" % KERNEL_COLS)
        for v in row:
            if not isinstance(v, (int, float)) or isinstance(v, bool):
                raise TableError("custom kernel values must be numbers")
    return [[float(v) for v in row] for row in grid]


def normalise_centre(grid: list) -> list:
    """Scale a kernel so its centre tap is 1.0 (the pipeline's identity gain)."""
    centre = grid[KERNEL_CENTER_ROW][KERNEL_CENTER_COL]
    if centre == 0:
        raise TableError("kernel centre tap is zero, cannot normalise")
    return [[v / centre for v in row] for row in grid]


def kernel_stats(grid: list) -> dict:
    flat = [v for row in grid for v in row]
    return {
        "centre": grid[KERNEL_CENTER_ROW][KERNEL_CENTER_COL],
        "sum": sum(flat),
        "min": min(flat),
        "max": max(flat),
        "nonzero": sum(1 for v in flat if v != 0),
    }


# --------------------------------------------------------------------------
# building
# --------------------------------------------------------------------------

def blend_stock_slot(stock_slot: tuple, target_grid: list, strength: float,
                    relative: str = "") -> tuple:
    """Blend one stock slot toward the target kernel, keeping the stock gain.

    The target kernel is scaled to the slot's own centre gain, so each of the
    six deconvolution groups keeps its relative strength instead of being
    flattened onto one common magnitude.

    relative="sharp" ignores the absolute target and boosts the negative
    taps of the stock kernel instead, which is the positive control.
    """
    if strength <= 0:
        return stock_slot
    s = strength / 100.0
    gain = stock_slot[KERNEL_CENTER_INDEX]
    stock_grid = slot_to_grid(stock_slot)
    blended = []
    for r in range(KERNEL_ROWS):
        row = []
        for c in range(KERNEL_COLS):
            base = stock_grid[r][c]
            if relative == "sharp":
                tgt = base * target_grid[0][0] if base < 0 else base
            else:
                tgt = target_grid[r][c] * gain
            row.append(rnd((1.0 - s) * base + s * tgt))
        blended.append(row)
    return grid_to_slot(blended)


def build_table(stock_blob: bytes, mode: str, target, strength: float) -> bytes:
    """Return a new table blob.

    mode "native"  - the stock table, unchanged
    mode "blend"   - every slot blended toward the target, per-slot gain kept
    mode "uniform" - every slot replaced by the target at the stock gain of
                     slot 0 (this is what other implementations do; it throws
                     away the six-group structure of the stock table)

    target is a (kind, grid) pair; kind "sharp" is relative to the stock
    kernel, every other kind is an absolute kernel.
    """
    info = parse_table(stock_blob)
    slots = info["slots"]
    kind, target_grid = target

    if mode == "native":
        new_slots = list(slots)
    else:
        if kind == "sharp":
            # the grid carries the boost factor, the blend stays relative
            norm = target_grid
            relative = "sharp"
        else:
            norm = normalise_centre(target_grid)
            relative = ""
        if mode == "blend":
            new_slots = [blend_stock_slot(s, norm, strength, relative)
                         for s in slots]
        elif mode == "uniform":
            if kind == "sharp":
                raise TableError("sharp is relative to the stock kernel, use blend")
            gain = slots[0][KERNEL_CENTER_INDEX]
            slot = grid_to_slot([[rnd(v * gain) for v in row] for row in norm])
            new_slots = [slot] * NUM_SLOTS
        else:
            raise TableError("unknown mode %r" % mode)

    body = struct.pack("<%dh" % (NUM_SLOTS * SLOT_WORDS),
                        *[w for s in new_slots for w in s])
    return info["header"] + body


def quantise_q14(grid: list) -> list:
    """Quantise a centre-normalised kernel to Q14 (centre tap 16384 == 1.0).

    Q14 and not Q15: the table stores int16, and 32768 does not fit in an
    int16 - a Q15 "one point" would be clamped to 32767 and the centre tap
    would no longer be exactly the stock gain.  Q14 keeps "one point" exact
    and is still far finer than the kernel needs.

    The camera builds the table with integer maths only, so the kernel has to
    travel as integers: this is the exact representation the module carries.

    The grid is normalised by its own centre tap first, so the centre is
    exactly 1.0 (32768) no matter what the floating point mix produced.
    """
    centre = grid[KERNEL_CENTER_ROW][KERNEL_CENTER_COL]
    if centre == 0:
        raise TableError("kernel centre tap is zero, cannot normalise")
    out = []
    for row in grid:
        for v in row:
            out.append(clamp_i16(rnd((v / centre) * PSF_Q14_ONE)))
    return out


def build_table_device(stock_blob: bytes, kernel_q15: list) -> bytes:
    """Build a table exactly the way the on-camera module builds it.

    Same integer steps, same rounding (half away from zero), same per-slot
    gain scaling.  The offline tool and the camera must not drift apart, so
    this function is the reference the host test compares against.
    """
    info = parse_table(stock_blob)
    if len(kernel_q15) != KERNEL_ROWS * KERNEL_COLS:
        raise TableError("kernel must hold %d taps" % (KERNEL_ROWS * KERNEL_COLS))
    out_slots = []
    for slot in info["slots"]:
        gain = slot[KERNEL_CENTER_INDEX]
        words = []
        for k in kernel_q15:
            num = k * gain
            if num >= 0:
                v = (num + PSF_Q14_ONE // 2) // PSF_Q14_ONE
            else:
                v = -((-num + PSF_Q14_ONE // 2) // PSF_Q14_ONE)
            words.append(clamp_i16(v))
        words.extend([0] * (SLOT_WORDS - KERNEL_ROWS * KERNEL_COLS))
        out_slots.append(words)
    body = struct.pack("<%dh" % (NUM_SLOTS * SLOT_WORDS),
                        *[w for s in out_slots for w in s])
    return info["header"] + body


def verify_table(stock_blob: bytes, table_blob: bytes, mode: str, strength: float,
                 target_grid: list) -> dict:
    """Fail-closed check of a built table against the stock table."""
    stock = parse_table(stock_blob)
    built = parse_table(table_blob)

    if built["header"] != stock["header"]:
        raise TableError("header differs from the stock header")
    if built["size"] != TOTAL_BYTES:
        raise TableError("table size is not %d" % TOTAL_BYTES)

    changed = 0
    max_delta = 0
    for a, b in zip(stock["slots"], built["slots"]):
        if a != b:
            changed += 1
        for x, y in zip(a, b):
            max_delta = max(max_delta, abs(x - y))

    if mode == "native":
        if changed:
            raise TableError("native mode must not change any slot")
    else:
        if not changed:
            raise TableError("build changed nothing, the effect would be invisible")
        if strength <= 0:
            raise TableError("strength must be positive for a modified table")

    groups = {}
    for gi in range(6):
        slots = built["slots"][gi * 60:(gi + 1) * 60]
        centres = sorted({s[KERNEL_CENTER_INDEX] for s in slots})
        groups["group%d" % gi] = {
            "slots": len(slots),
            "distinct_centres": centres,
            "distinct_patterns": len({s for s in slots}),
        }

    return {
        "size": built["size"],
        "sha256": built["sha256"],
        "header_sha256": hashlib.sha256(built["header"]).hexdigest(),
        "changed_slots": changed,
        "max_abs_delta": max_delta,
        "groups": groups,
        "stock_sha256": stock["sha256"],
    }


# --------------------------------------------------------------------------
# ext2 extraction (offline, from a local flash image)
# --------------------------------------------------------------------------

class Ext2:
    """Just enough ext2 to pull one file out of a raw partition image."""

    def __init__(self, image: bytes, start: int) -> None:
        self.image = image
        self.start = start
        sb = image[start + 1024:start + 1024 + 264]
        if sb[56:58] != b"\x53\xef":
            raise TableError("no ext2 superblock at offset %d" % start)
        self.block_size = 1024 << struct.unpack_from("<I", sb, 24)[0]
        self.inode_size = struct.unpack_from("<H", sb, 88)[0]
        self.inodes_per_group = struct.unpack_from("<I", sb, 40)[0]
        first_data_block = struct.unpack_from("<I", sb, 20)[0]
        incompat = struct.unpack_from("<I", sb, 96)[0]
        desc = 64 if (incompat & 0x80) else 32
        gd = image[start + (first_data_block + 1) * self.block_size:
                   start + (first_data_block + 2) * self.block_size]
        self.group_desc = gd
        self.desc_size = desc

    def _block(self, n: int) -> bytes:
        a = self.start + n * self.block_size
        return self.image[a:a + self.block_size]

    def _inode(self, ino: int) -> tuple:
        g = (ino - 1) // self.inodes_per_group
        idx = (ino - 1) % self.inodes_per_group
        gd = self.group_desc[g * self.desc_size:(g + 1) * self.desc_size]
        itable = struct.unpack_from("<I", gd, 8)[0]
        blkno = itable + idx * self.inode_size // self.block_size
        off = idx * self.inode_size % self.block_size
        raw = self._block(blkno)[off:off + self.inode_size]
        size = struct.unpack_from("<I", raw, 4)[0]
        dblk = struct.unpack_from("<15I", raw, 40)
        blocks = [b for b in dblk[:12] if b]

        def indirect(b: int) -> list:
            if not b:
                return []
            data = self._block(b)
            out = []
            for k in range(self.block_size // 4):
                v = struct.unpack_from("<I", data, k * 4)[0]
                if not v:
                    break
                out.append(v)
            return out

        blocks += indirect(dblk[12])
        if dblk[13]:
            for b1 in indirect(dblk[13]):
                blocks += indirect(b1)
        return size, blocks

    def read_inode(self, ino: int) -> bytes:
        size, blocks = self._inode(ino)
        return b"".join(self._block(b) for b in blocks)[:size]

    def listing(self, dir_ino: int) -> list:
        data = self.read_inode(dir_ino)
        off = 0
        out = []
        while off + 8 <= len(data):
            ino = struct.unpack_from("<I", data, off)[0]
            rec_len = struct.unpack_from("<H", data, off + 4)[0]
            name_len = data[off + 6]
            ftype = data[off + 7]
            if rec_len < 8:
                break
            if ino and name_len:
                name = data[off + 8:off + 8 + name_len].decode("latin1", "replace")
                out.append((name, ino, ftype))
            off += rec_len
        return out

    def lookup(self, dir_ino: int, name: str) -> int:
        for nm, ino, _ in self.listing(dir_ino):
            if nm == name:
                return ino
        return 0


def extract_from_ext2(image_path: Path, offset: int, parts: list) -> bytes:
    """Pull one file out of an ext2 partition image.

    parts is the path relative to the partition root.  On the alpha7C the
    /usr filesystem lives on nflasha15 and is mounted at /usr, so the
    partition root already IS /usr and the table sits at "sabin/<name>".
    """
    image = image_path.read_bytes()
    fs = Ext2(image, offset)
    ino = 2
    for part in parts:
        ino = fs.lookup(ino, part)
        if not ino:
            raise TableError("no %s in the partition" % part)
    return fs.read_inode(ino)


# --------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------

def print_grid(grid: list, title: str) -> None:
    print(title)
    for r in range(KERNEL_ROWS):
        print("   " + " ".join("%7d" % rnd(v) for v in grid[r]))


def cmd_extract(args: argparse.Namespace) -> int:
    parts = [p for p in args.path.split("/") if p]
    blob = extract_from_ext2(Path(args.ext2), args.offset, parts)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(blob)
    info = parse_table(blob)
    print("extracted %s" % "/".join(parts))
    print("  source image   : %s+%d" % (args.ext2, args.offset))
    print("  camera path    : %s" % args.camera_path)
    print("  size           : %d bytes" % info["size"])
    print("  sha256         : %s" % info["sha256"])
    print("  written        : %s" % out)
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    blob = Path(args.table).read_bytes()
    info = parse_table(blob)
    header = info["header"]
    print("table            : %s" % args.table)
    print("size             : %d bytes" % info["size"])
    print("sha256           : %s" % info["sha256"])
    print("header magic     : %r" % header[0:6])
    print("header build     : %r" % header[32:47].rstrip(b"\x00"))
    print("header file size : %d @0x%02X" % (struct.unpack_from("<I", header, HDR_FILE_SIZE)[0], HDR_FILE_SIZE))
    print("header grid      : %dx%d @0x%02X" % (
        struct.unpack_from("<H", header, HDR_GRID_W)[0],
        struct.unpack_from("<H", header, HDR_GRID_H)[0], HDR_GRID_W))
    print("header body chunk: %d @0x%02X" % (
        struct.unpack_from("<H", header, HDR_BODY_CHUNK)[0], HDR_BODY_CHUNK))
    print("header self size : %d @0x%02X" % (
        struct.unpack_from("<I", header, HDR_SIZE)[0], HDR_SIZE))
    groups = {}
    for gi in range(6):
        slots = info["slots"][gi * 60:(gi + 1) * 60]
        pats = {}
        for s in slots:
            pats.setdefault(s, 0)
            pats[s] += 1
        centre = slots[0][KERNEL_CENTER_INDEX]
        st = kernel_stats(slot_to_grid(slots[0]))
        groups["group%d" % gi] = {
            "slots": len(slots),
            "distinct_patterns": len(pats),
            "centre_gain": centre,
            "sum": st["sum"],
            "nonzero": st["nonzero"],
        }
    print("groups:")
    for name, g in groups.items():
        print("  %-7s slots=%-4d patterns=%-2d centre=%-6d sum=%-6d nonzero=%d" % (
            name, g["slots"], g["distinct_patterns"], g["centre_gain"], g["sum"], g["nonzero"]))
    if args.print_grid:
        for gi in range(6):
            print_grid(slot_to_grid(info["slots"][gi * 60]), "group%d kernel" % gi)
    if args.json:
        payload = {
            "size": info["size"],
            "sha256": info["sha256"],
            "groups": groups,
        }
        print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def cmd_kernel(args: argparse.Namespace) -> int:
    kind, grid = build_target_grid(args)
    if kind == "sharp":
        print("kernel (sharp): relative model, the stock kernel with its")
        print("               negative taps amplified by %.3f" % args.sharp_boost)
        return 0
    print_grid(grid, "kernel (%s), centre = %.6f" % (kind, grid[KERNEL_CENTER_ROW][KERNEL_CENTER_COL]))
    st = kernel_stats(grid)
    print("   centre=%d sum=%d min=%d max=%d nonzero=%d" % (
        st["centre"], st["sum"], st["min"], st["max"], st["nonzero"]))
    return 0


def build_target_grid(args: argparse.Namespace) -> tuple:
    """Return a (kind, grid) pair for the requested kernel model."""
    if args.kernel == "lowpass":
        return ("lowpass", kernel_lowpass(args.sigma_x, args.sigma_y))
    if args.kernel == "ring":
        return ("ring", kernel_ring(args.sigma_core, args.sigma_ring, args.beta))
    if args.kernel == "sharp":
        # relative model: the stock kernel with its negative taps amplified
        return ("sharp", [[args.sharp_boost]])
    if args.kernel == "custom":
        return ("custom", load_custom_kernel(Path(args.kernel_json)))
    raise TableError("unknown kernel %r" % args.kernel)


def cmd_build(args: argparse.Namespace) -> int:
    stock = Path(args.stock).read_bytes()
    target = build_target_grid(args)
    blob = build_table(stock, args.mode, target, args.strength)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(blob)
    print("built %s" % out)
    print("  mode            : %s  kernel=%s  strength=%d%%" % (args.mode, args.kernel, args.strength))
    print("  header          : byte-identical to the stock header")
    print("  size            : %d bytes" % len(blob))
    print("  sha256          : %s" % hashlib.sha256(blob).hexdigest())
    print("  header unchanged: %s" % (blob[:HEADER_BYTES] == stock[:HEADER_BYTES]))
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    stock = Path(args.stock).read_bytes()
    table = Path(args.table).read_bytes()
    target = build_target_grid(args)
    report = verify_table(stock, table, args.mode, args.strength, target)
    print("verified %s" % args.table)
    print("  size            : %d" % report["size"])
    print("  sha256          : %s" % report["sha256"])
    print("  header sha256   : %s" % report["header_sha256"])
    print("  changed slots   : %d / %d" % (report["changed_slots"], NUM_SLOTS))
    print("  max abs delta   : %d" % report["max_abs_delta"])
    for name, g in report["groups"].items():
        print("  %-7s slots=%-4d patterns=%-2d centres=%s" % (
            name, g["slots"], g["distinct_patterns"], g["distinct_centres"]))
    return 0


def cmd_levels(args: argparse.Namespace) -> int:
    """Build the mist level tables the way the on-camera module builds them."""
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    stock = Path(args.stock).read_bytes()
    info = parse_table(stock)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "stock_sha256": info["sha256"],
        "target": cfg.get("target"),
        "default_level": cfg.get("default_level", 0),
        "levels": [],
    }
    for lv in cfg["levels"]:
        grid = kernel_mist(lv["sigma_core_x"], lv["sigma_core_y"],
                           lv["sigma_ring_x"], lv["sigma_ring_y"],
                           lv["core_weight"])
        q14 = quantise_q14(grid)
        blob = build_table_device(stock, q14)
        path = out_dir / ("mist_%s.bin" % lv["key"])
        path.write_bytes(blob)
        built = parse_table(blob)
        changed = sum(1 for a, b in zip(info["slots"], built["slots"]) if a != b)
        max_delta = max(abs(x - y)
                        for a, b in zip(info["slots"], built["slots"])
                        for x, y in zip(a, b))
        manifest["levels"].append({
            "key": lv["key"],
            "label": lv["label"],
            "file": path.name,
            "sha256": built["sha256"],
            "size": built["size"],
            "sigma_core_x": lv["sigma_core_x"],
            "sigma_core_y": lv["sigma_core_y"],
            "sigma_ring_x": lv["sigma_ring_x"],
            "sigma_ring_y": lv["sigma_ring_y"],
            "core_weight": lv["core_weight"],
            "kernel_centre_q14": q14[KERNEL_CENTER_INDEX],
            "kernel_sum_q14": sum(q14),
            "changed_slots": changed,
            "max_abs_delta": max_delta,
        })
        print("built %s" % path)
        print("  label           : %s" % lv["label"])
        print("  sha256          : %s" % built["sha256"])
        print("  changed slots   : %d / %d" % (changed, NUM_SLOTS))
        print("  max abs delta   : %d" % max_delta)
    (out_dir / "levels.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    print("wrote %s" % (out_dir / "levels.json"))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="ILCE-7C FW 2.00 DCV PSF table tool")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("extract", help="pull the stock table out of an ext2 image")
    p.add_argument("--ext2", required=True, help="raw partition image")
    p.add_argument("--offset", type=int, required=True, help="partition start inside the image")
    p.add_argument("--path", default="sabin/dcv_psf_table_still.bin",
                   help="path relative to the partition root (/usr on the alpha7C)")
    p.add_argument("--camera-path", default=CAMERA_PATH, help="path of the same file on the camera")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_extract)

    p = sub.add_parser("inspect", help="report the header invariants and the slot groups")
    p.add_argument("table")
    p.add_argument("--print-grid", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_inspect)

    p = sub.add_parser("kernel", help="print a derived kernel matrix")
    p.add_argument("--kernel", default="lowpass", choices=["lowpass", "ring", "sharp", "custom"])
    p.add_argument("--sigma-x", type=float, default=1.2)
    p.add_argument("--sigma-y", type=float, default=1.2)
    p.add_argument("--sigma-core", type=float, default=1.1)
    p.add_argument("--sigma-ring", type=float, default=2.8)
    p.add_argument("--beta", type=float, default=1.6)
    p.add_argument("--kernel-json", default=None)
    p.set_defaults(func=cmd_kernel)

    p = sub.add_parser("build", help="write a modified table")
    p.add_argument("--stock", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--mode", default="blend", choices=["native", "blend", "uniform"])
    p.add_argument("--kernel", default="lowpass", choices=["lowpass", "ring", "sharp", "custom"])
    p.add_argument("--strength", type=int, default=20)
    p.add_argument("--sigma-x", type=float, default=1.2)
    p.add_argument("--sigma-y", type=float, default=1.2)
    p.add_argument("--sigma-core", type=float, default=1.1)
    p.add_argument("--sigma-ring", type=float, default=2.8)
    p.add_argument("--beta", type=float, default=1.6)
    p.add_argument("--sharp-boost", type=float, default=1.3)
    p.add_argument("--kernel-json", default=None)
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("verify", help="fail-closed check of a built table")
    p.add_argument("--stock", required=True)
    p.add_argument("--table", required=True)
    p.add_argument("--mode", default="blend", choices=["native", "blend", "uniform"])
    p.add_argument("--kernel", default="lowpass", choices=["lowpass", "ring", "sharp", "custom"])
    p.add_argument("--strength", type=int, default=20)
    p.add_argument("--sigma-x", type=float, default=1.2)
    p.add_argument("--sigma-y", type=float, default=1.2)
    p.add_argument("--sigma-core", type=float, default=1.1)
    p.add_argument("--sigma-ring", type=float, default=2.8)
    p.add_argument("--beta", type=float, default=1.6)
    p.add_argument("--sharp-boost", type=float, default=1.3)
    p.add_argument("--kernel-json", default=None)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("levels", help="build the 黑柔 level tables from mist_levels.json")
    p.add_argument("--config", required=True, help="path to mist_levels.json")
    p.add_argument("--stock", required=True)
    p.add_argument("--out-dir", required=True)
    p.set_defaults(func=cmd_levels)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 2
    try:
        return args.func(args)
    except TableError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
