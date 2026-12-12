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
PKG=r"D:\A7C项目开发\a7c-emulator-lab\release\look-merge-v1\a7c-look-merged-18.bin"
OUT=r"D:\A7C项目开发\a7c-emulator-lab\release\look-merge-v1\LookPicker.mod"
up=read(UP)
pkg=read(PKG)
print("upstream mod sha", sha(up), len(up))
print("pkg sha", sha(pkg), len(pkg))
magic,ver,flags=struct.unpack_from("<4sII", up, 0)
code_size=struct.unpack_from("<I", up, 44)[0]
fnv_field=struct.unpack_from("<I", up, 48)[0]
bss=struct.unpack_from("<I", up, 52)[0]
on=struct.unpack_from("<I", up, 56)[0]
off=struct.unpack_from("<I", up, 60)[0]
hook=struct.unpack_from("<I", up, 64)[0]
print("SMOD", magic, "ver",ver,"flags",flags,"code_size",code_size,"fnv %08x"%fnv_field,"bss",bss,"on",on,"off",off,"hook",hook)
data_off=68+hook*40
print("data_off",data_off,"code region",[data_off,data_off+code_size],"file tail len",len(up)-(data_off+code_size))
print("FNV recompute over code:", "%08x"%fnv1a_32(up[data_off:data_off+code_size]), "match", fnv1a_32(up[data_off:data_off+code_size])==fnv_field)
REC_BASE=0x656C
STRIDE=2048
HDR=8
MAG_OFF=8
COEF_OFF=28
GAM_OFF=44
GRID_OFF=428
NAME_BASE=0x6100
NAME_STRIDE=24
def pkg_records(pkg):
    ver,cnt,rsz=struct.unpack_from("<III", pkg, 8)
    out=[]
    for i in range(cnt):
        r=pkg[20+i*rsz:20+(i+1)*rsz]
        rid=r[0:32].split(b"\0")[0].decode("utf-8")
        nm=r[32:96].split(b"\0")[0].decode("utf-8")
        out.append((rid,nm,r))
    return out
def check_builtin(mod):
    ok=True
    for i in range(18):
        base=REC_BASE+i*STRIDE
        slot,one=struct.unpack_from("<2I", mod, base)
        g=struct.unpack_from("<96I", mod, base+GAM_OFF)
        m=struct.unpack_from("<9h", mod, base+MAG_OFF)
        good = (slot==i and one==1 and g[95]>=950 and g[95]<=1100 and all(g[k+1]>=g[k] for k in range(95)) and 800<=m[0]<=1600 and 800<=m[8]<=1600)
        if not good:
            ok=False
            print("  record %d BAD slot=%d one=%d g95=%d m=%s" % (i,slot,one,g[95],m))
    print("builtin layout check:", "PASS" if ok else "FAIL")
    return ok
def build(up, pkg):
    recs=pkg_records(pkg)
    assert len(recs)==18, len(recs)
    out=bytearray(up)
    for i,(rid,nm,r) in enumerate(recs):
        payload=r[112:2152]
        assert len(payload)==2040
        base=REC_BASE+i*STRIDE
        out[base+HDR:base+STRIDE]=payload
        nb=nm.encode("utf-8")
        assert len(nb)<=23, (nm,len(nb))
        off=NAME_BASE+i*NAME_STRIDE
        out[off:off+NAME_STRIDE]=nb+b"\0"*(NAME_STRIDE-len(nb))
    data_off=68+struct.unpack_from("<I",up,64)[0]*40
    code_size=struct.unpack_from("<I",up,44)[0]
    f=fnv1a_32(bytes(out[data_off:data_off+code_size]))
    struct.pack_into("<I", out, 48, f)
    return bytes(out)
check_builtin(up)
new=build(up, pkg)
print("built len",len(new),"sha",sha(new))
data_off=68+struct.unpack_from("<I",up,64)[0]*40
code_size=struct.unpack_from("<I",up,44)[0]
print("FNV recompute", "%08x"%fnv1a_32(new[data_off:data_off+code_size]), "field", "%08x"%struct.unpack_from("<I",new,48)[0])
recs=pkg_records(pkg)
allok=True
for i,(rid,nm,r) in enumerate(recs):
    base=REC_BASE+i*STRIDE
    same_payload = new[base+HDR:base+STRIDE]==r[112:2152]
    nm2=new[NAME_BASE+i*NAME_STRIDE:NAME_BASE+(i+1)*NAME_STRIDE].split(b"\0")[0].decode("utf-8")
    slot,one=struct.unpack_from("<2I", new, base)
    if not (same_payload and nm2==nm and slot==i and one==1):
        allok=False
        print("  slot %d FAIL payload=%s name=%s slot=%d one=%d" % (i,same_payload,nm2,slot,one))
print("slot verify:", "PASS" if allok else "FAIL")
diff=[i for i in range(len(up)) if up[i]!=new[i]]
lo=min(diff); hi=max(diff)
print("diff bytes",len(diff),"range %06X..%06X" % (lo,hi))
allowed_name=set(range(NAME_BASE,NAME_BASE+18*NAME_STRIDE))
allowed_rec=set(range(REC_BASE+HDR,REC_BASE+17*STRIDE+STRIDE))
bad=[d for d in diff if d not in allowed_name and d not in allowed_rec and not (48<=d<52)]
print("unexpected diff bytes:", len(bad), [hex(x) for x in bad[:10]])
print("names now:")
for i in range(18):
    print("  %2d %-18s | %s" % (i, recs[i][1], new[NAME_BASE+i*NAME_STRIDE:NAME_BASE+(i+1)*NAME_STRIDE].split(b"\0")[0].decode("utf-8")))
open(OUT,"wb").write(new)
print("WROTE", OUT, len(new), sha(new))
