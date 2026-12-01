# -*- coding: utf-8 -*-
"""构造一个最小 SBServer 夹具并调用 eos_core_cli，验证补丁字节与文件流程。"""
import os, subprocess, sys, tempfile

OFF_A = 0x00AD6ECE
OFF_B = 0x00AD6F55
G0, G1 = 0x00AD6568, 0x00AD65B9

def make_fixture(path):
    d = bytearray(OFF_B + 64)
    d[G0:G0+2] = b"\xFF\x15"
    d[G1:G1+2] = b"\xFF\x15"
    d[OFF_A:OFF_A+6] = bytes([0xFF, 0x15, 0x9C, 0xBD, 0x52, 0x00])
    d[OFF_B:OFF_B+6] = bytes([0x8B, 0x41, 0x04, 0x89, 0x47, 0x04])
    open(path, "wb").write(d)

def main():
    cli = sys.argv[1]
    work = tempfile.mkdtemp(prefix="eos_smoke_")
    src = os.path.join(work, "SBServer.exe")
    make_fixture(src)
    ip = "101.42.168.230"
    r = subprocess.run([cli, src, ip], capture_output=True, text=True)
    print(r.stdout.strip()); print(r.stderr.strip())
    assert r.returncode == 0, "exit %s" % r.returncode
    out = os.path.join(work, "SBServer_repair.exe")
    assert os.path.isfile(out), "output missing"
    patched = open(out, "rb").read()
    assert patched[OFF_A:OFF_A+6] == bytes([0xB8, 101, 42, 168, 230, 0x90]), "A point mismatch"
    assert patched[OFF_B:OFF_B+6] == b"\x90" * 6, "B point mismatch"
    orig = open(src, "rb").read()
    assert orig[OFF_A:OFF_A+6] == bytes([0xFF, 0x15, 0x9C, 0xBD, 0x52, 0x00]), "source mutated!"
    print("[PASS] A/B patched correctly; original untouched; ->", out)

    # 二次运行（对 _repair 再换 IP），输出 _repair_repair.exe，验证可换 IP
    r2 = subprocess.run([cli, out, "8.8.8.8"], capture_output=True, text=True)
    print(r2.stdout.strip())
    assert r2.returncode == 0
    out2 = os.path.join(work, "SBServer_repair_repair.exe")
    assert os.path.isfile(out2)
    p2 = open(out2, "rb").read()
    assert p2[OFF_A:OFF_A+6] == bytes([0xB8, 8, 8, 8, 8, 0x90])
    print("[PASS] re-patch with new IP works")

if __name__ == "__main__":
    main()
