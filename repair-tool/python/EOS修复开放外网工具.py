# -*- coding: utf-8 -*-
"""
EOS 修复开放外网工具  (GUI)   by:damiao
界面程序：补丁核心逻辑位于原生模块 eos_core.dll（Rust 编译），本文件不含任何
偏移 / 字节签名 / 校验细节，只负责界面、文案与调用。
"""

import os
import sys
import ctypes
import threading
import traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# 文件拖拽: tkinterdnd2; 未安装时自动退化为仅“浏览”按钮。 by:damiao
try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    _DND_AVAILABLE = True
except Exception:
    _DND_AVAILABLE = False


DEFAULT_IP = "127.0.0.1"   # IP 输入框默认值 by:damiao


# ====================================================================
# 原生核心桥接：所有补丁逻辑都在 eos_core.dll 内（Rust，可再加壳）
# ====================================================================
class _CEosResult(ctypes.Structure):
    _fields_ = [
        ("code", ctypes.c_int),
        ("warn_private", ctypes.c_int),
        ("ip", ctypes.c_uint8 * 16),
        ("out_path", ctypes.c_uint8 * 1024),
    ]


# 错误码由原生层定义；文案只保留在界面层
_ERR_MSG = {
    1:  "请先选择或拖入 SBServer.exe",
    2:  "找不到文件。",
    3:  "请选择 .exe 文件（SBServer.exe）",
    4:  "读取文件失败。",
    5:  "写入输出文件失败（文件可能被占用）。",
    6:  "操作未能在当前环境中完成，请关闭可能的调试/监控类程序后重试。",
    10: "IP 地址格式不正确，应为 4 段，例如 101.42.168.230",
    11: "IP 地址某一段不是纯数字。",
    12: "IP 地址每一段必须在 0-255 之间。",
    20: "文件大小异常，不是正确的 SBServer.exe，已中止。",
    21: "文件版本校验失败，已中止，未做任何修改。",
}


def _candidate_dirs():
    """兼容源码运行 / Nuitka onefile / standalone 的资源查找目录。"""
    dirs = []
    # Nuitka onefile 解压目录
    base = os.path.dirname(os.path.abspath(__file__))
    dirs.append(base)
    # 独立运行时的 exe 目录
    if getattr(sys, "frozen", False):
        dirs.append(os.path.dirname(sys.executable))
    # Nuitka 注入的 onefile 临时目录
    if "__compiled__" in globals():
        try:
            dirs.append(os.path.dirname(sys.argv[0]))
        except Exception:
            pass
    # 去重并保持顺序
    out = []
    for d in dirs:
        if d and d not in out:
            out.append(d)
    return out


_native = None


def _load_native():
    """加载并返回 (dll, 函数)；失败抛出带中文说明的异常。"""
    global _native
    if _native is not None:
        return _native
    last = None
    for d in _candidate_dirs():
        p = os.path.join(d, "eos_core.dll")
        if os.path.isfile(p):
            try:
                lib = ctypes.WinDLL(p)
                fn = lib.ec_run
                fn.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                               ctypes.POINTER(_CEosResult)]
                fn.restype = ctypes.c_int
                _native = (lib, fn)
                return _native
            except OSError as e:
                last = e
    raise OSError("无法加载核心模块 eos_core.dll：%s"
                  % (last or "文件不存在"))


def _cstr(buf):
    return bytes(buf).split(b"\x00", 1)[0].decode("utf-8", errors="replace")


def native_repair(exe_path, ip):
    """调用原生核心。成功返回 dict，失败抛出 RepairError(可读文案)。"""
    _, fn = _load_native()
    out = _CEosResult()
    code = fn(exe_path.strip().strip('"').encode("utf-8"),
              ip.strip().encode("utf-8"), ctypes.byref(out))
    if code == 0:
        return {
            "out_path": _cstr(out.out_path),
            "ip": _cstr(out.ip),
            "private_warn": bool(out.warn_private),
        }
    raise RepairError(_ERR_MSG.get(code, "发生未预期错误，代码 %d。" % code))


def _resource_path(name):
    """在内置数据目录/脚本目录找资源。 by:damiao"""
    for d in _candidate_dirs():
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


class RepairError(Exception):
    """业务错误: 只把可读信息提示给用户。 by:damiao"""
    pass


# ====================================================================
# GUI  by:damiao
# ====================================================================
class App(TkinterDnD.Tk if _DND_AVAILABLE else tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("EOS修复开放外网工具 by:damiao")
        self.geometry("640x430")
        self.minsize(560, 400)
        try:                                  # 任务栏分组图标
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "damiao.eos.repairtool")
        except Exception:
            pass
        ico = _resource_path("cat.ico")
        if ico:
            try:
                self.iconbitmap(default=ico)
            except Exception:
                pass
        self._build_ui()

    def _build_ui(self):
        pad = {"padx": 10, "pady": 6}
        frm = ttk.Frame(self)
        frm.pack(fill="both", expand=True, padx=12, pady=12)

        row_ip = ttk.Frame(frm); row_ip.pack(fill="x", **pad)
        ttk.Label(row_ip, text="公网 IP：", width=10).pack(side="left")
        self.ip_var = tk.StringVar(value=DEFAULT_IP)
        ttk.Entry(row_ip, textvariable=self.ip_var).pack(
            side="left", fill="x", expand=True)

        row_exe = ttk.Frame(frm); row_exe.pack(fill="x", **pad)
        ttk.Label(row_exe, text="SBServer：", width=10).pack(side="left")
        self.exe_var = tk.StringVar()
        self.exe_entry = ttk.Entry(row_exe, textvariable=self.exe_var)
        self.exe_entry.pack(side="left", fill="x", expand=True)
        ttk.Button(row_exe, text="浏览…", command=self._browse).pack(
            side="left", padx=(8, 0))

        ttk.Label(frm,
                  text="可直接把 SBServer.exe 拖到上面的输入框" if _DND_AVAILABLE
                  else "（拖拽不可用，请点“浏览…”选择）",
                  foreground="#888888").pack(anchor="w", padx=10)

        row_btn = ttk.Frame(frm); row_btn.pack(fill="x", **pad)
        self.ok_btn = ttk.Button(row_btn, text="确　定", command=self._on_ok)
        self.ok_btn.pack(side="left")
        ttk.Button(row_btn, text="清空提示", command=self._clear_log).pack(
            side="left", padx=8)

        ttk.Label(frm, text="提示信息：").pack(anchor="w", padx=10, pady=(8, 0))
        box = ttk.Frame(frm, relief="sunken", borderwidth=1)
        box.pack(fill="both", expand=True, padx=10, pady=6)
        self.log_text = tk.Text(box, height=8, wrap="word", state="disabled",
                                background="#fafafa")
        self.log_text.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(box, command=self.log_text.yview)
        sb.pack(side="right", fill="y")
        self.log_text.configure(yscrollcommand=sb.set)

        ttk.Label(self, text="by:damiao", foreground="#999999").pack(
            side="bottom", anchor="se", padx=12, pady=(0, 6))

        if _DND_AVAILABLE:
            try:
                self.exe_entry.drop_target_register(DND_FILES)
                self.exe_entry.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass

    def _on_drop(self, event):
        for p in self.tk.splitlist(event.data or ""):
            p = p.strip("{}")
            if p.lower().endswith(".exe"):
                self.exe_var.set(p)
                return
        if event.data:
            self.exe_var.set(self.tk.splitlist(event.data)[0].strip("{}"))

    def _browse(self):
        p = filedialog.askopenfilename(
            title="选择 SBServer.exe",
            filetypes=[("可执行文件", "*.exe"), ("所有文件", "*.*")])
        if p:
            self.exe_var.set(p)

    def _log(self, msg):
        def append():
            self.log_text.configure(state="normal")
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        self.after(0, append)

    def _clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    def _on_ok(self):
        ip, exe = self.ip_var.get().strip(), self.exe_var.get().strip()
        if not ip:
            messagebox.showwarning("提示", "请填写公网 IP 地址。"); return
        if not exe:
            messagebox.showwarning("提示", "请选择或拖入 SBServer.exe。"); return
        if not os.path.isfile(exe.strip('"')):
            messagebox.showwarning("提示", "选择的 exe 文件不存在，请重新选择。"); return
        self.ok_btn.configure(state="disabled")
        self._clear_log()
        self._log("[..] 正在处理，请稍候……")
        threading.Thread(target=self._worker, args=(exe, ip), daemon=True).start()

    def _worker(self, exe, ip):
        try:
            res = native_repair(exe, ip)
            if res["private_warn"]:
                self._log("[!] 提醒：你输入的 %s 看起来是内网/回环地址，"
                          "公网客户端可能无法连接。" % res["ip"])
            self._log("[+] SBServer.exe 已执行公网IP补丁，请查看同级目录下SBServer_repair.exe")
            self._log("    输出文件：%s" % res["out_path"])
            self._log("[+] 注意WorldListServer 日志可显示 Address[%s:11000]" % res["ip"])
            self._log("[+] 注意安全组需要额外开放11000端口")
            self._log("[*] 原始 exe 未被修改；请改用生成的 _repair.exe 启动。")
        except RepairError as e:
            self._log("[×] 修复失败：%s" % e)
        except Exception:
            self._log("[×] 发生未预期错误，请确认选择的是正确的 SBServer.exe。")
            self._log(traceback.format_exc().splitlines()[-1])
        finally:
            self.after(0, lambda: self.ok_btn.configure(state="normal"))


if __name__ == "__main__":
    App().mainloop()
