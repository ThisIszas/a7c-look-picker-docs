"""Self-contained MIT SMOD v1/v2 packer for Sony ILCE-7C (alpha7C) Mod Loader v2.

Derived from ivica00/bionz-x-research (MIT, commit 5fcef14f0c441312f91a66c4a91d5572081e1b00):
  tools/research/pack_mod.py + tools/research/pack_mod_v2.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from pathlib import Path

SMOD_MAGIC = 0x444F4D53  # "SMOD"
SMOD_V1_VERSION = 1
SMOD_V1_HEADER_FMT = "<III32sIIIIII"
SMOD_V1_HOOK_FMT = "<II16s16s"
SMOD_MAX_HOOKS = 8
SMOD_MAX_PATCH = 16
SMOD_FLAG_STATE_INIT = 1

NO_FIXUP = 0xFF
FLAG_RELOC = 4
FLAG_AUTO_ON = 8
FLAG_ACTION = 16
FLAG_SUBMENU = 32
RELOC_MAGIC = 0x31434C52
SUBMENU_MAGIC = 0x554E4D53
SUBMENU_MAX_ITEMS = 8
SUBMENU_MAX_OPTS = 6
LARGE_POOL = 256


def fnv1a_32(data: bytes) -> int:
    h = 0x811C9DC5
    for b in data:
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return h


def enc_utf8(text: str, cap: int) -> bytes:
    """UTF-8 encode, keeping whole characters so the result stays valid UTF-8."""
    out = bytearray()
    for ch in text:
        b = ch.encode("utf-8")
        if len(out) + len(b) > cap:
            break
        out += b
    return bytes(out)


def extract_elf_text(elf_bytes: bytes, expected_code_addr: int | None = None) -> tuple[int, bytes, dict[str, int]]:
    hdr = struct.unpack_from("<16sHHIIIIIHHHHHH", elf_bytes)
    if hdr[0][:7] != b"\x7fELF\x01\x01\x01" or hdr[2] != 40 or hdr[-3] != 40:
        raise ValueError("Invalid ARM32 little-endian ELF header")

    sections = [struct.unpack_from("<10I", elf_bytes, hdr[6] + i * 40) for i in range(hdr[-2])]
    ns = sections[hdr[-1]]
    names = elf_bytes[ns[4] : ns[4] + ns[5]]

    text = None
    syms: dict[str, int] = {}
    for sec in sections:
        name = names[sec[0] : names.index(0, sec[0])].decode(errors="replace")
        if name == ".text":
            text = sec
        elif (sec[2] & 2) and sec[5] and name not in (".text", ".ARM.exidx", ".ARM.attributes"):
            raise ValueError(f"Unmapped allocatable ELF section: {name}")
        elif sec[1] == 2:
            strtab = sections[sec[6]]
            strings = elf_bytes[strtab[4] : strtab[4] + strtab[5]]
            for off in range(0, sec[5], 16):
                st_name, st_value, *_ = struct.unpack_from("<IIIBBH", elf_bytes, sec[4] + off)
                if st_name:
                    sym = strings[st_name : strings.index(0, st_name)].decode(errors="replace")
                    syms[sym] = st_value

    if text is None or (text[5] % 4) != 0:
        raise ValueError("Missing or unaligned .text section")
    if expected_code_addr is not None and text[3] != expected_code_addr:
        raise ValueError(f".text address {hex(text[3])} != expected {hex(expected_code_addr)}")

    code = elf_bytes[text[4] : text[4] + text[5]]
    return text[3], code, syms


def pack_smod(
    name: str,
    code_addr: int,
    code: bytes,
    hooks: list[tuple[int, bytes, bytes]],
    state_addr: int = 0,
    state_size: int = 0,
    flags: int = 0,
    state_init: bytes | None = None,
) -> bytes:
    """Pack an SMOD v1 blob."""
    if state_init is not None:
        if not state_addr or len(state_init) != state_size:
            raise ValueError("state_init must be exactly state_size bytes with a state_addr")
        flags |= SMOD_FLAG_STATE_INIT
    if len(hooks) > SMOD_MAX_HOOKS:
        raise ValueError(f"Too many hooks: {len(hooks)} > {SMOD_MAX_HOOKS}")
    if (len(code) % 4) != 0 or not code:
        raise ValueError("Code must be non-empty and 4-byte aligned")

    name_bytes = enc_utf8(name, 31)
    checksum = fnv1a_32(code)
    header = struct.pack(
        SMOD_V1_HEADER_FMT,
        SMOD_MAGIC,
        SMOD_V1_VERSION,
        flags,
        name_bytes,
        code_addr,
        len(code),
        state_addr,
        state_size,
        len(hooks),
        checksum,
    )

    hook_blobs = bytearray()
    for target_addr, orig_bytes, hook_bytes in hooks:
        if len(orig_bytes) != len(hook_bytes) or not (1 <= len(orig_bytes) <= SMOD_MAX_PATCH):
            raise ValueError(f"Invalid patch length at {hex(target_addr)}")
        hook_blobs.extend(
            struct.pack(
                SMOD_V1_HOOK_FMT,
                target_addr,
                len(orig_bytes),
                orig_bytes.ljust(SMOD_MAX_PATCH, b"\x00"),
                hook_bytes.ljust(SMOD_MAX_PATCH, b"\x00"),
            )
        )

    return header + bytes(hook_blobs) + code + (state_init or b"")


def pack_submenu_table(
    items: list[tuple[str, int, list[str]]],
    bss_off: int,
    bss_size: int,
    cfg_off: int = 0,
) -> bytes:
    """Pack an SMNU nested submenu trailer (header + items + FNV-1a)."""
    if not 1 <= len(items) <= SUBMENU_MAX_ITEMS:
        raise ValueError(f"submenu must have 1..{SUBMENU_MAX_ITEMS} items")
    if bss_off < 0 or bss_off > 255 or bss_off + len(items) > bss_size:
        raise ValueError(
            f"submenu bss_off ({bss_off}) + {len(items)} items must fit inside --bss ({bss_size})"
        )
    body = bytearray(struct.pack("<IBBHI", SUBMENU_MAGIC, len(items), bss_off, 0, cfg_off))
    for label, default_idx, opts in items:
        if not 2 <= len(opts) <= SUBMENU_MAX_OPTS:
            raise ValueError(f"submenu item {label!r} must have 2..{SUBMENU_MAX_OPTS} options")
        if not 0 <= default_idx < len(opts):
            raise ValueError(f"submenu item {label!r} default {default_idx} out of range")
        lbl_b = enc_utf8(label, 23)
        if len(lbl_b) > 23:
            raise ValueError(f"submenu label {label!r} exceeds 23 UTF-8 bytes")
        opt_blob = bytearray(SUBMENU_MAX_OPTS * 18)
        for idx, opt in enumerate(opts):
            ob = enc_utf8(opt, 17)
            if len(ob) > 17:
                raise ValueError(f"submenu option {opt!r} exceeds 17 UTF-8 bytes")
            opt_blob[idx * 18 : idx * 18 + len(ob)] = ob
        body += struct.pack("<BB2x24s", len(opts), default_idx, lbl_b.ljust(24, b"\x00"))
        body += opt_blob
    body += struct.pack("<I", fnv1a_32(bytes(body)))
    return bytes(body)


def read_layout(path: Path) -> dict[str, tuple[int, int]]:
    """Library file name -> reference range from a /proc/PID/maps capture."""
    ranges: dict[str, list[int]] = {}
    last = None
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) < 5 or "-" not in parts[0]:
            continue
        lo, hi = (int(x, 16) for x in parts[0].split("-"))
        name = parts[5].rsplit("/", 1)[-1] if len(parts) > 5 and parts[5].startswith("/") else None
        if name:
            r = ranges.setdefault(name, [lo, hi])
            r[0], r[1] = min(r[0], lo), max(r[1], hi)
            last = name
        elif len(parts) == 5 and last and ranges[last][1] == lo:
            ranges[last][1] = hi
            last = None
        else:
            last = None
    return {k: (v[0], v[1]) for k, v in ranges.items()}


def data_words(elf: bytes, data_symbols=()) -> list[tuple[int, int]]:
    """(offset, region length) of 4-aligned words in .text inside '$d' mapping-symbol regions."""
    hdr = struct.unpack_from("<16sHHIIIIIHHHHHH", elf)
    secs = [struct.unpack_from("<10I", elf, hdr[6] + i * 40) for i in range(hdr[-2])]
    names = elf[secs[hdr[-1]][4] : secs[hdr[-1]][4] + secs[hdr[-1]][5]]
    text_idx = next(i for i, sec in enumerate(secs) if names[sec[0] : names.index(0, sec[0])] == b".text")
    text = secs[text_idx]
    marks, named = [], set()
    for sec in secs:
        if sec[1] != 2:
            continue
        strtab = secs[sec[6]]
        for off in range(0, sec[5], 16):
            st_name, value, _, _, _, shndx = struct.unpack_from("<IIIBBH", elf, sec[4] + off)
            name = elf[strtab[4] + st_name : elf.index(0, strtab[4] + st_name)]
            if shndx == text_idx and name[:2] in (b"$d", b"$t", b"$a"):
                marks.append((value - text[3], name[:2]))
            elif shndx == text_idx and name.decode(errors="replace") in data_symbols:
                named.add(value - text[3])
    marks.sort()
    out = []
    for i, (start, kind) in enumerate(marks):
        if kind != b"$d":
            continue
        end = marks[i + 1][0] if i + 1 < len(marks) else text[5]
        if any(start <= n < end for n in named):
            continue
        out += [(o, end - start) for o in range((start + 3) & ~3, end - 3, 4)]
    return out


def reloc_table(code: bytes, elf: bytes, layout: dict[str, tuple[int, int]], hook_targets, skip=(), data_symbols=()):
    def lib_of(v):
        return next((n for n, (lo, hi) in layout.items() if lo <= v < hi), None)

    used, rel, report = [], [], []
    for t in hook_targets:
        n = lib_of(t)
        if n is None:
            raise ValueError(f"hook target {t:#x} is not inside a library of the reference layout")
        if n not in used:
            used.append(n)
    for off, region in data_words(elf, data_symbols):
        v = struct.unpack_from("<I", code, off)[0]
        n = lib_of(v)
        if n is None or v in skip:
            continue
        if region > LARGE_POOL:
            raise ValueError(
                f"word {off:#x} ({v:#x}) is in a {region}-byte data region; name embedded data with --data-symbol"
            )
        if n not in used:
            used.append(n)
        rel.append(off | used.index(n) << 24)
        report.append({"offset": hex(off), "value": hex(v), "lib": n})
    if len(used) > 8 or len(rel) > 1024:
        raise ValueError("relocation table exceeds 8 libraries or 1024 words")
    blob = struct.pack("<IHH", RELOC_MAGIC, len(used), len(rel))
    for n in used:
        if len(n) > 23:
            raise ValueError(f"library name too long: {n}")
        blob += struct.pack("<II24s", *layout[n], n.encode())
    blob += struct.pack(f"<{len(rel)}I", *rel)
    blob += struct.pack("<I", fnv1a_32(blob))
    return blob, report, {n: [hex(layout[n][0]), hex(layout[n][1])] for n in used}


def thumb_abs_template(target: int, entry_off: int, length: int) -> tuple[bytes, int]:
    """Absolute Thumb jump into the mod: ldr.w pc, [pc, #k]; .word (base + entry_off)."""
    if target % 4 == 0:
        tmpl = b"\xdf\xf8\x04\xf0\x00\xbf\x00\xbf" + struct.pack("<I", entry_off)
        fix = 8
    elif target % 4 == 2:
        tmpl = b"\x00\xbf\xdf\xf8\x00\xf0" + struct.pack("<I", entry_off)
        fix = 6
    else:
        raise ValueError("hook target must be halfword aligned")
    if length < len(tmpl):
        raise ValueError(f"hook at {target:#x} needs {len(tmpl)} original bytes, got {length}")
    return tmpl.ljust(length, b"\x00"), fix


def pack_smod_v2(name, code, on_off=0, off_off=0, bss_size=0, hooks=(), flags=0):
    if not code or len(code) % 4:
        raise ValueError("code must be non-empty and 4-byte aligned")
    for off in (on_off, off_off):
        if off and (not off & 1 or off >= len(code)):
            raise ValueError("lifecycle offsets must be Thumb entries inside the code")
    hdr = struct.pack(
        "<III32s6I",
        SMOD_MAGIC,
        2,
        flags,
        enc_utf8(name, 31),
        len(code),
        fnv1a_32(code),
        bss_size,
        on_off,
        off_off,
        len(hooks),
    )
    blob = bytearray(hdr)
    for target, orig, tmpl, fix in hooks:
        if not 1 <= len(orig) <= 16 or len(tmpl) != len(orig):
            raise ValueError(f"invalid hook at {target:#x}")
        blob += struct.pack("<IBB2x16s16s", target, len(orig), fix, orig.ljust(16, b"\0"), tmpl.ljust(16, b"\0"))
    return bytes(blob) + code


def main():
    ap = argparse.ArgumentParser(description="Pack a position-independent ARM Thumb ELF into SMOD v2 (.mod).")
    ap.add_argument("--elf", type=Path, required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--on", help="symbol called after ON (receives 1)")
    ap.add_argument("--off", help="symbol called before OFF (receives 0)")
    ap.add_argument("--bss", type=int, default=0, help="zero-initialized bytes after the code")
    ap.add_argument("--hook", action="append", default=[], help="TARGET:ORIGHEX:SYMBOL (absolute Thumb jump)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--reloc-layout", type=Path, help="reference /proc/PID/maps capture (adds RLC1 table)")
    ap.add_argument("--no-reloc", action="append", default=[], help="literal value that must not be relocated")
    ap.add_argument("--auto-on", action="store_true", help="the core switches the mod ON when first listed")
    ap.add_argument("--action", action="store_true", help="command item: runs and closes menu")
    ap.add_argument("--submenu-item", action="append", default=[], help="LABEL:DEFAULT_IDX:OPT0|OPT1[|...]")
    ap.add_argument("--submenu-bss-off", type=int, default=0)
    ap.add_argument("--submenu-cfg", help="Thumb symbol called with reason=2 on live edit")
    ap.add_argument("--data-symbol", action="append", default=[], help="embedded data blob symbol")
    a = ap.parse_args()
    if a.action and a.submenu_item:
        raise SystemExit("--action and --submenu-item cannot be combined")
    elf = a.elf.read_bytes()
    _, code, syms = extract_elf_text(elf, expected_code_addr=0)

    def sym(n):
        if n not in syms or not syms[n] & 1:
            raise SystemExit(f"symbol {n} missing or not Thumb")
        return syms[n]

    hooks = []
    for spec in a.hook:
        t, orig_hex, s = spec.split(":")
        target, orig = int(t, 0), bytes.fromhex(orig_hex)
        tmpl, fix = thumb_abs_template(target, sym(s), len(orig))
        hooks.append((target, orig, tmpl, fix))
    table, report, libs = b"", [], {}
    if a.reloc_layout:
        missing = [d for d in a.data_symbol if d not in syms]
        if missing:
            raise SystemExit(f"unknown --data-symbol {missing}")
        table, report, libs = reloc_table(
            code,
            elf,
            read_layout(a.reloc_layout),
            [h[0] for h in hooks],
            {int(v, 0) for v in a.no_reloc},
            a.data_symbol,
        )
    submenu_blob = b""
    if a.submenu_item:
        parsed_items = []
        for raw_item in a.submenu_item:
            parts = raw_item.split(":", 2)
            if len(parts) != 3:
                raise SystemExit(f"invalid --submenu-item {raw_item!r}; expected LABEL:DEFAULT_IDX:OPT0|OPT1")
            lbl, def_s, opt_s = parts
            parsed_items.append((lbl, int(def_s, 0), opt_s.split("|")))
        cfg_off = sym(a.submenu_cfg) if a.submenu_cfg else 0
        submenu_blob = pack_submenu_table(parsed_items, a.submenu_bss_off, a.bss, cfg_off)
    blob = (
        pack_smod_v2(
            a.name,
            code,
            sym(a.on) if a.on else 0,
            sym(a.off) if a.off else 0,
            a.bss,
            hooks,
            flags=(FLAG_RELOC if table else 0)
            | (FLAG_AUTO_ON if a.auto_on else 0)
            | (FLAG_ACTION if a.action else 0)
            | (FLAG_SUBMENU if submenu_blob else 0),
        )
        + table
        + submenu_blob
    )
    a.out.write_bytes(blob)
    info = {
        "name": a.name,
        "file": str(a.out),
        "code_bytes": len(code),
        "hooks": len(hooks),
        "submenu_items": len(a.submenu_item),
        "size": len(blob),
        "sha256": hashlib.sha256(blob).hexdigest(),
    }
    if table:
        info.update(reloc_libs=libs, reloc_words=report)
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
