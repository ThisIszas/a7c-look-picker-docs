import struct, zlib, hashlib
def read(p):
    return open(p,"rb").read()
def fnv1a_32(data):
    h=0x811C9DC5
    for b in data:
        h=((h^b)*0x01000193) & 0xFFFFFFFF
    return h
def sha(b):
    return hashlib.sha256(b).hexdigest()
UP=r"D:\A7C项目开发\sony-a7c-open-plugin\release\v0.3-sd-boot\sd_card_files\mods\LookPicker.mod"
OUTMOD=r"D:\A7C项目开发\a7c-emulator-lab\release\look-merge-v1\LookPicker.mod"
PKGSRC=r"D:\A7C项目开发\a7c-emulator-lab\release\look-merge-v1\a7c-look-merged-18.bin"
PKGOUT=PKGSRC
REC_BASE=0x656C
STRIDE=2048
NAME_BASE=0x6100
NAME_STRIDE=24
# 作者给定的「原名 / 通俗简称」表（src/short_names.h，按档 id 查），顺序 = 我们胶片向包的槽位顺序
SHORT=[
 ("FL","zv1m2-fl"),
 ("FL2","sony-fl2w"),
 ("FL3","sony-fl3w"),
 ("IN","zv1m2-in"),
 ("PT","zv1m2-pt"),
 ("富士 Pro（标准）","fuji-provia"),
 ("富士 CC","fuji-cc"),
 ("富士 NC","fuji-nc"),
 ("富士 RA","fuji-reala"),
 ("富士 NN","fuji-nn"),
 ("富士 AC（黑白）","fuji-acros"),
 ("GR 正片","ricoh-gr-pos"),
 ("GR 负片","ricoh-gr-neg"),
 ("徕卡 M9","leica-m9-standard"),
 ("柯达 Portra400","kodak-portra-400"),
 ("柯达 Gold200","kodak-gold-200"),
 ("柯达 2383","kodak-2383"),
 ("CineStill 800T","cinestill-800t"),
]
def pkg_rename(pkg):
    out=bytearray(pkg)
    ver,cnt,rsz=struct.unpack_from("<III", out, 8)
    assert cnt==18 and rsz==2156, (cnt,rsz)
    for i,(nm,rid) in enumerate(SHORT):
        off=20+i*rsz
        cur=out[off:off+32].split(b"\0")[0].decode("utf-8")
        assert cur==rid, (i,cur,rid)
        nb=nm.encode("utf-8")
        assert len(nb)<=63
        out[off+32:off+96]=nb+b"\0"*(64-len(nb))
        struct.pack_into("<I", out, off+2152, zlib.crc32(bytes(out[off:off+2152])) & 0xFFFFFFFF)
    body_len=20+cnt*rsz
    struct.pack_into("<I", out, body_len, zlib.crc32(bytes(out[:body_len])) & 0xFFFFFFFF)
    return bytes(out)
def mod_build(up, pkg):
    ver,cnt,rsz=struct.unpack_from("<III", pkg, 8)
    out=bytearray(up)
    for i,(nm,rid) in enumerate(SHORT):
        rec=pkg[20+i*rsz:20+(i+1)*rsz]
        base=REC_BASE+i*STRIDE
        assert struct.unpack_from("<2I", out, base)==(i,1), (i, struct.unpack_from("<2I", out, base))
        out[base+8:base+STRIDE]=rec[112:2152]
        nb=nm.encode("utf-8")
        assert len(nb)<=23, (nm,len(nb))
        off=NAME_BASE+i*NAME_STRIDE
        out[off:off+NAME_STRIDE]=nb+b"\0"*(NAME_STRIDE-len(nb))
    data_off=68+struct.unpack_from("<I",up,64)[0]*40
    code_size=struct.unpack_from("<I",up,44)[0]
    f=fnv1a_32(bytes(out[data_off:data_off+code_size]))
    struct.pack_into("<I", out, 48, f)
    return bytes(out)
up=read(UP)
src=read(PKGSRC)
print("src pkg sha", sha(src))
pkg=pkg_rename(src)
print("renamed pkg sha", sha(pkg), len(pkg))
ver,cnt,rsz=struct.unpack_from("<III", pkg, 8)
body_len=20+cnt*rsz
ok=True
for i,(nm,rid) in enumerate(SHORT):
    off=20+i*rsz
    rec=pkg[off:off+2156]
    stored=struct.unpack_from("<I", rec, 2152)[0]
    calc=zlib.crc32(rec[:2152]) & 0xFFFFFFFF
    rname=rec[32:96].split(b"\0")[0].decode("utf-8")
    rrid=rec[0:32].split(b"\0")[0].decode("utf-8")
    if stored!=calc or rname!=nm or rrid!=rid:
        ok=False; print("  slot",i,"FAIL",stored==calc,rname,rrid)
fc=struct.unpack_from("<I", pkg, body_len)[0]
fc2=zlib.crc32(pkg[:body_len]) & 0xFFFFFFFF
print("pkg verify: rec-crc+names", "PASS" if ok else "FAIL", "| file crc", "PASS" if fc==fc2 else "FAIL")
new=mod_build(up, pkg)
data_off=68+struct.unpack_from("<I",up,64)[0]*40
code_size=struct.unpack_from("<I",up,44)[0]
f1=fnv1a_32(new[data_off:data_off+code_size])
f2=struct.unpack_from("<I", new, 48)[0]
print("mod sha", sha(new), len(new), "FNV", "%08x"%f1, "field", "%08x"%f2, "match", f1==f2)
mok=True
for i,(nm,rid) in enumerate(SHORT):
    rec=pkg[20+i*rsz:20+(i+1)*rsz]
    base=REC_BASE+i*STRIDE
    if new[base+8:base+STRIDE]!=rec[112:2152]:
        ok=False; print("  payload slot",i,"FAIL")
    got=new[NAME_BASE+i*NAME_STRIDE:NAME_BASE+(i+1)*NAME_STRIDE].split(b"\0")[0].decode("utf-8")
    if got!=nm:
        ok=False; print("  name slot",i,"FAIL",got)
    if struct.unpack_from("<2I", new, base)!=(i,1):
        ok=False; print("  hdr slot",i,"FAIL")
print("mod verify:", "PASS" if ok else "FAIL")
diff=[i for i in range(len(up)) if up[i]!=new[i]]
allowed=set(range(NAME_BASE,NAME_BASE+18*NAME_STRIDE))|set(range(REC_BASE+8,REC_BASE+17*STRIDE+STRIDE))
bad=[d for d in diff if d not in allowed and not (48<=d<52)]
print("diff bytes", len(diff), "unexpected", len(bad))
for i,(nm,rid) in enumerate(SHORT):
    print("  %2d %-22s %s" % (i, rid, nm))
open(PKGOUT,"wb").write(pkg)
open(OUTMOD,"wb").write(new)
print("WROTE", PKGOUT, sha(pkg))
print("WROTE", OUTMOD, sha(new))
