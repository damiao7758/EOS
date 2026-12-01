# -*- coding: utf-8 -*-
"""直接加载 release eos_core.dll（已内置反调试），用 ctypes 验证：
1) 正常无调试环境不被误伤（code=0），导出名为无语义的 ec_run；
2) A/B 字节补丁正确、原文件未改、可换 IP；错误码 21/6 等行为正确。
"""
import ctypes, os, sys, tempfile

DLL = os.path.join(os.path.dirname(__file__), "..", "target", "release", "eos_core.dll")
OFF_A, OFF_B = 0x00AD6ECE, 0x00AD6F55
G0, G1 = 0x00AD6568, 0x00AD65B9


class R(ctypes.Structure):
    _fields_ = [("code", ctypes.c_int), ("warn_private", ctypes.c_int),
                ("ip", ctypes.c_uint8 * 16), ("out_path", ctypes.c_uint8 * 1024)]


def cstr(b):
    return bytes(b).split(b"\0", 1)[0].decode()


lib = ctypes.WinDLL(os.path.abspath(DLL))
assert hasattr(lib, "ec_run"), "expected export ec_run"
assert not hasattr(lib, "eos_repair"), "old semantic export must be gone"
fn = lib.ec_run
fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(R)]
fn.restype = ctypes.c_int


def run(src, ip):
    r = R()
    code = fn(src.encode("utf-8"), ip.encode("utf-8"), ctypes.byref(r))
    return code, cstr(r.ip), cstr(r.out_path), r.warn_private


def fixture(work):
    d = bytearray(OFF_B + 64)
    d[G0:G0 + 2] = b"\xFF\x15"
    d[G1:G1 + 2] = b"\xFF\x15"
    d[OFF_A:OFF_A + 6] = bytes([0xFF, 0x15, 0x9C, 0xBD, 0x52, 0x00])
    d[OFF_B:OFF_B + 6] = bytes([0x8B, 0x41, 0x04, 0x89, 0x47, 0x04])
    p = os.path.join(work, "SBServer.exe")
    open(p, "wb").write(d)
    return p


work = tempfile.mkdtemp(prefix="eos_adbg_")
src = fixture(work)

# 1) 正常环境必须 code=0（反调试不能误伤）
code, ip, out, warn = run(src, "101.42.168.230")
assert code == 0, "normal env rejected by anti-debug? code=%d" % code
assert warn == 0 and ip == "101.42.168.230"
patched = open(out, "rb").read()
assert patched[OFF_A:OFF_A + 6] == bytes([0xB8, 101, 42, 168, 230, 0x90])
assert patched[OFF_B:OFF_B + 6] == b"\x90" * 6
assert open(src, "rb").read()[OFF_A:OFF_A + 2] == b"\xFF\x15", "source mutated"
print("[PASS] 正常环境未被误伤，A/B 补丁正确，原文件未改 ->", os.path.basename(out))

# 2) 换 IP 再处理（幂等/可重复）
code2, _, out2, _ = run(out, "8.8.8.8")
assert code2 == 0, code2
assert open(out2, "rb").read()[OFF_A:OFF_A + 6] == bytes([0xB8, 8, 8, 8, 8, 0x90])
print("[PASS] 已补丁文件可换 IP")

# 3) 内网警告标志
_, _, _, warnp = run(src, "192.168.1.1")
assert warnp == 1, "private warn expected"
print("[PASS] 内网地址 warn=1")

# 4) 版本不符 -> 21，且零修改
bad = os.path.join(work, "bad.exe")
d = bytearray(open(src, "rb").read()); d[G0] = 0x00; open(bad, "wb").write(d)
code3, _, _, _ = run(bad, "1.2.3.4")
assert code3 == 21, code3
assert open(bad, "rb").read()[G0] == 0x00
print("[PASS] 版本不符 code=21 且零修改")

# 5) 非法 IP -> 12
code4, _, _, _ = run(src, "999.1.1.1")
assert code4 == 12, code4
print("[PASS] 非法 IP code=12")

print("ALL DLL ANTI-DEBUG SMOKE TESTS PASSED")
