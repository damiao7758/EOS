import ctypes, os, struct, sys

DLL = r"target/release/ecq.dll"
FIX = r"../fixtures"

lib = ctypes.WinDLL(DLL)
ec = lib.ec_run
# ec_run(op, a, alen, b, blen, aux, out, outcap, outlen_ptr, prog)
ec.argtypes = [
    ctypes.c_int,
    ctypes.POINTER(ctypes.c_ubyte), ctypes.c_uint64,
    ctypes.POINTER(ctypes.c_ubyte), ctypes.c_uint64,
    ctypes.c_char_p,
    ctypes.POINTER(ctypes.c_ubyte), ctypes.c_uint64,
    ctypes.POINTER(ctypes.c_uint64),
    ctypes.POINTER(ctypes.c_int64),
    ctypes.c_void_p,
]
ec.restype = ctypes.c_int

PROG = ctypes.WINFUNCTYPE(None, ctypes.c_uint64, ctypes.c_uint64, ctypes.c_size_t)
calls = {"n": 0}
def _cb(d, t, ctx):
    calls["n"] += 1
cb = PROG(_cb)

def call(op, a, b=None, aux=None, cap_extra=64):
    ab = (ctypes.c_ubyte * len(a)).from_buffer_copy(a) if a else None
    bb = None
    if b:
        bb = (ctypes.c_ubyte * len(b)).from_buffer_copy(b)
    olen = ctypes.c_uint64(0)
    info = (ctypes.c_int64 * 2)()
    infop = ctypes.cast(info, ctypes.POINTER(ctypes.c_int64))
    # query
    code = ec(op, ab, len(a or b""), bb, len(b or b""),
              aux.encode() if aux else None, None, 0, ctypes.byref(olen), infop, cb)
    assert code == 0, f"query code={code} op={op}"
    need = olen.value
    out = (ctypes.c_ubyte * (need + cap_extra))()
    code = ec(op, ab, len(a or b""), bb, len(b or b""),
              aux.encode() if aux else None, out, need + cap_extra, ctypes.byref(olen), infop, cb)
    assert code == 0, f"fill code={code} op={op}"
    res = bytes(out[:olen.value])
    call.last_info = (int(info[0]), int(info[1]))
    return res

def kind(a):
    r = call(1, a)
    return r[0]

fails = 0
for name in ["sbscene", "fire", "gamecn"]:
    d = os.path.join(FIX, name)
    data = open(os.path.join(d, "in.bin"), "rb").read()
    expect = open(os.path.join(d, "expect.bin"), "rb").read()
    csvraw = open(os.path.join(d, "backfill.csv"), "rb").read()

    # wrap/unwrap roundtrip on the plain package
    enc = call(2, data)
    assert kind(enc) == 1, f"{name}: wrapped kind"
    assert enc[:4] != data[:4]
    dec = call(3, enc)
    assert dec == data, f"{name}: decrypt roundtrip mismatch"

    # CSV backfill via dual-buffer op=5
    patched = call(5, data, b=csvraw)
    assert patched == expect, f"{name}: patch mismatch lens {len(patched)} vs {len(expect)}"
    delta, changed = call.last_info
    assert changed >= 1 and delta == (len(expect) - len(data)), f"{name}: patch info {delta},{changed}"

    # stats op=6
    st = call(6, data)
    ver, lic, nc, ecnt, icnt = struct.unpack_from("<iiiii", st, 0)

    # export name rows op=4 -> neutral TAB rows, UTF-8, line count == names
    exported = call(4, data, aux="auto")
    assert exported.count(b"\n") == nc, f"{name}: name row count"

    print(f"{name}: ver={ver} names={nc} exports={ecnt} imports={icnt} rows={len(exported)}")
    assert nc > 0

print("progress callbacks:", calls["n"])
print("REVERSE-TEST OK")
