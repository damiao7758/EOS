# -*- coding: utf-8 -*-
"""原生核心桥接层：凭据、口令摘要、安全令牌均由 msvcp140r.dll 在进程内提供，
Python 侧只做界面与数据库驱动，不保留任何机密常量。DLL 命中调试/注入环境时
返回中性错误码 6，由界面给出普通提示。"""
import ctypes
import os
import sys

CORE_DLL = "msvcp140r.dll"

# op 选择码（与原生端约定，无语义）
_OP_SECRET = 1
_OP_HASH = 2
_OP_TOKEN = 3

# secret 选择码
_SQL_USER, _SQL_PWD, _MY_USER, _MY_PWD = 1, 2, 3, 4

# 错误码 -> 界面文案
_ERR_MSG = {
    1: "核心参数错误。",
    4: "安全随机源不可用。",
    6: "当前环境受限，操作未能完成，请关闭调试/监控类程序后重试。",
}


class CoreError(Exception):
    pass


class _Out(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_int),
        ("len", ctypes.c_int),
        ("buf", ctypes.c_uint8 * 256),
    ]


def _candidate_dirs():
    dirs = [os.path.dirname(os.path.abspath(__file__))]
    if getattr(sys, "frozen", False):
        dirs.append(os.path.dirname(sys.executable))
    if "__compiled__" in globals():
        try:
            dirs.append(os.path.dirname(sys.argv[0]))
        except Exception:
            pass
    out = []
    for d in dirs:
        if d and d not in out:
            out.append(d)
    return out


_lib = None


def _load():
    global _lib
    if _lib is not None:
        return _lib
    last = None
    for d in _candidate_dirs():
        p = os.path.join(d, CORE_DLL)
        if os.path.isfile(p):
            try:
                lib = ctypes.WinDLL(p)
                fn = lib.ec_run
                fn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_char_p,
                               ctypes.POINTER(_Out)]
                fn.restype = ctypes.c_int
                _lib = (lib, fn)
                return _lib
            except OSError as e:
                last = e
    raise CoreError("无法加载核心模块：%s" % (last or "文件不存在"))


def _call(op, sel, text):
    _, fn = _load()
    out = _Out()
    arg = text.encode("utf-8") if text is not None else None
    code = fn(op, sel, arg, ctypes.byref(out))
    if code == 0:
        return bytes(out.buf[:out.len]).decode("utf-8", errors="replace")
    raise CoreError(_ERR_MSG.get(code, "核心模块返回错误码 %d。" % code))


def sql_user():
    return _call(_OP_SECRET, _SQL_USER, "")


def sql_password():
    return _call(_OP_SECRET, _SQL_PWD, "")


def mysql_user():
    return _call(_OP_SECRET, _MY_USER, "")


def mysql_password():
    return _call(_OP_SECRET, _MY_PWD, "")


def web_hash_password(password: str) -> str:
    """与网页 hash_pass() 完全一致的摘要，算法在原生核心内实现。"""
    return _call(_OP_HASH, 0, password or "")


def gen_token(n: int = 64) -> str:
    return _call(_OP_TOKEN, 0, str(int(n)))
