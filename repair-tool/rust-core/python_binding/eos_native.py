# -*- coding: utf-8 -*-
"""
eos_native.py —— 用 ctypes 调用原生核心 eos_core.dll 的薄封装。
GUI 只负责界面与中文文案；所有补丁逻辑都在 Rust 编译的原生 DLL 内。

对应终态架构：
    Python(tkinter UI)  --ctypes-->  eos_core.dll(核心补丁逻辑, 可再套 VMProtect)
"""
import ctypes
import os

# 错误码必须与 Rust 端 RepairError.code() / IpError / PatchError 一致
_MSG = {
    1:  "请先选择或拖入目标文件。",
    2:  "找不到文件。",
    3:  "请选择 .exe 文件。",
    4:  "读取文件失败。",
    5:  "写入输出文件失败。",
    6:  "运行环境校验未通过，已中止。",
    10: "IP 地址格式不正确，应为 4 段。",
    11: "IP 地址存在非数字段。",
    12: "IP 地址每一段必须在 0-255 之间。",
    20: "文件大小异常，不是正确的目标文件，已中止。",
    21: "文件版本校验失败，已中止，未做任何修改。",
}


class _CEosResult(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_int),
        ("warn_private", ctypes.c_int),
        ("ip", ctypes.c_uint8 * 16),
        ("out_path", ctypes.c_uint8 * 1024),
    ]


def _dll_path():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, "eos_core.dll")


_lib = None


def _load():
    global _lib
    if _lib is None:
        lib = ctypes.WinDLL(_dll_path())
        lib.ec_run.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(_CEosResult)
        ]
        lib.ec_run.restype = ctypes.c_int
        _lib = lib
    return _lib


def _cstr_to_text(buf):
    raw = bytes(buf)
    raw = raw.split(b"\x00", 1)[0]
    return raw.decode("utf-8", errors="replace")


def make_repair(exe_path, ip):
    """
    返回 dict:
      成功 {"ok": True, "out_path": str, "ip": str, "private_warn": bool}
      失败 {"ok": False, "code": int, "message": str}
    """
    lib = _load()
    out = _CEosResult()
    code = lib.ec_run(
        exe_path.strip().strip('"').encode("utf-8"),
        ip.strip().encode("utf-8"),
        ctypes.byref(out),
    )
    if code == 0:
        return {
            "ok": True,
            "out_path": _cstr_to_text(out.out_path),
            "ip": _cstr_to_text(out.ip),
            "private_warn": bool(out.warn_private),
        }
    return {"ok": False, "code": code, "message": _MSG.get(code, "未预期错误。")}
