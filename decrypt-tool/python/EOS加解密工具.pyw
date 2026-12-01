# -*- coding: utf-8 -*-
"""
EOS客户端文件加解密工具 by:damiao
================================
图形界面，把文件拖入列表后点击按钮即可加密 / 解密，也可一键自动判断方向：
  · 加密：普通文件 -> 同名 .enc
  · 解密：加密文件 -> 去掉 .enc / .dec 后缀还原

对 .u 资源文件，解密后还可以把其中的名称/文本导出为 CSV 查看；
勾选自动项时，解密 .u 会顺带生成 CSV。配置类文件解密后即为可编辑文本。
加解密两个方向严格互逆，不会损坏文件。
出处：by:damiao
"""
import os
import time
import base64
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import eos_crypto as ec
import u_package as up
import u_patch as upa
from icon_data import ICON_PNG_B64

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    _DND = True
except Exception:
    _DND = False

AUTHOR = "by:damiao"

HELP_TEXT = """EOS客户端文件加解密工具  使用说明  {a}

【基本操作】
1. 把文件拖进下方列表，或点“添加文件”（可多选，也可拖入整个文件夹）。
2. 列表每项前面会标注当前状态：加密 / 已解密资源 / 普通文件。
3. 选择处理方式：
     · 自动处理：自动判断每个文件该加密还是解密（推荐，最省事）
       列表里若有改好的名称表 CSV，会自动走“回填+加密”，不会去加密 CSV 本身
     · 加密 / 解密：手动指定方向（CSV 不是加解密对象，请用回填）
     · 解析为CSV：把 .u 资源文件里的文本、名称导出成表格，方便查看

【两类文件】
  · .ini / .int 等配置文件：解密后就是可直接阅读、编辑的文本，改完再加密即可。
  · .u 资源文件：先解密，再用“解析为CSV”导出表格，文本可任意加长缩短。

【修改 .u 里的文字（CSV 回填）】
  1. 解密 .u（得到 .u.out），勾选自动解析会同时生成“名称表.csv”。
  2. 用 Excel/WPS 打开 CSV，只改“文本”那一列（“原文”列别动），直接保存即可，
     无论它存成 UTF-8、ANSI(GBK) 还是 Unicode 文本，工具都能自动识别。
  3. 把“改好的 CSV”和“对应的 .u.out”一起拖进列表。
  4. 点“CSV回填+加密”：自动把修改写回资源包并生成可直接使用的加密文件。
  · 文本变长、变短、中英文互改都支持；每次写回都会自检，发现不安全会中止，
    不会损坏文件。旧版导出的 CSV（没有“原文”列）也能回填。

【输出（不覆盖原文件）】
  · 加密：生成“原名.enc”
  · 解密：自动去掉 .enc / .dec 后缀保存
  · CSV：生成同名的“名称表.csv”，可用 Excel 直接打开
  · 回填：生成“_回填.u.out”和可直接使用的“_回填.u”（加密）
  · 所有结果都是新文件，不会删除或改动你拖入的原文件。

【常见提示】
  · 提示“已是加密格式 / 没有加密”：方向选反了，改用“自动处理”即可。
  · CSV 回填要把 CSV 和它对应的 .u.out 一起放进列表，二者同名即可配对。
  · 大文件处理需要一些时间，请等待进度条走完。

{a}""".format(a=AUTHOR)


class App(TkinterDnD.Tk if _DND else tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("EOS客户端文件加解密工具  " + AUTHOR)
        self.geometry("780x680")
        self.minsize(700, 600)
        self.files = []
        self.busy = False
        self._set_icon()
        self._build()

    def _set_icon(self):
        """标题栏/任务栏图标：内嵌 PNG 兜底，再用 Win32 原生 API 加载同目录 cat.ico。
        不使用 tk 的 iconbitmap——多尺寸(含256)ICO 时它会静默失败并清掉已设图标。"""
        try:
            png = base64.b64decode(ICON_PNG_B64)
            self._icon_img = tk.PhotoImage(data=png)
            self.iconphoto(True, self._icon_img)
        except Exception:
            self._icon_img = None
        try:
            ico = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cat.ico")
            if os.path.exists(ico):
                self._apply_native_icon(ico)
        except Exception:
            pass
        # 让 Windows 任务栏也显示独立图标（AppUserModelID）
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("damiao.eos.tool")
        except Exception:
            pass

    def _apply_native_icon(self, ico_path):
        """用 Win32 LoadImage 读取多尺寸 ICO，经 WM_SETICON 设置标题栏(小)和任务栏(大)图标。"""
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        WM_SETICON = 0x0080
        ICON_SMALL, ICON_BIG = 0, 1
        u.LoadImageW.restype = wintypes.HANDLE
        u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, ctypes.c_uint,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.SendMessageW.restype = wintypes.LPARAM
        u.SendMessageW.argtypes = [wintypes.HWND, ctypes.c_uint,
                                   wintypes.WPARAM, wintypes.LPARAM]
        self.update_idletasks()
        hwnd = self.winfo_id()
        sx = u.GetSystemMetrics(49) or 16     # SM_CXSMICON
        sy = u.GetSystemMetrics(50) or 16     # SM_CYSMICON
        bx = u.GetSystemMetrics(11) or 32     # SM_CXICON
        by = u.GetSystemMetrics(12) or 32     # SM_CYICON
        h_big = u.LoadImageW(None, ico_path, IMAGE_ICON, bx, by, LR_LOADFROMFILE)
        h_small = u.LoadImageW(None, ico_path, IMAGE_ICON, sx, sy, LR_LOADFROMFILE)
        # 先设大图标再设小图标
        if h_big:
            u.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_big)
        if h_small:
            u.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_small)
        return bool(h_big or h_small)

    def _build(self):
        style = ttk.Style(self)
        try:
            style.theme_use("vista")
        except Exception:
            pass

        top = ttk.Frame(self, padding=(14, 12, 14, 4))
        top.pack(fill="x")
        head = ttk.Frame(top)
        head.pack(fill="x")
        ttk.Label(head, text="EOS客户端文件加解密工具",
                  font=("Microsoft YaHei", 15, "bold")).pack(side="left")
        ttk.Button(head, text="说明", width=6, command=self.show_help).pack(side="right")
        ttk.Label(top,
                  text="把文件拖到列表或点“添加文件”；“自动处理”按文件头判断加/解密。.u 解密后可二次解析为 CSV。",
                  foreground="#555").pack(anchor="w", pady=(4, 0))
        if not _DND:
            ttk.Label(top, text="（未装 tkinterdnd2，拖拽不可用，请用“添加文件”）",
                      foreground="#b05020").pack(anchor="w")

        opt = ttk.Frame(self, padding=(14, 6, 14, 0))
        opt.pack(fill="x")
        self.auto_parse = tk.BooleanVar(value=True)
        ttk.Checkbutton(opt, text="解密 .u / .u.dec 后自动二次解析为 CSV（名称表）",
                        variable=self.auto_parse).pack(side="left")

        btns = ttk.Frame(self, padding=(14, 6, 14, 4))
        btns.pack(fill="x")
        ttk.Button(btns, text="添加文件", command=self.add_files).pack(side="left")
        ttk.Button(btns, text="清空列表", command=self.clear_files).pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="移除选中", command=self.remove_selected).pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="解析为CSV", command=lambda: self.run("parse")).pack(side="left", padx=(16, 0))
        ttk.Button(btns, text="CSV回填+加密", command=self.run_backfill).pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="自动处理", command=lambda: self.run("auto")).pack(side="right")
        ttk.Button(btns, text="解密", command=lambda: self.run("dec")).pack(side="right", padx=(0, 8))
        ttk.Button(btns, text="加密", command=lambda: self.run("enc")).pack(side="right")

        listframe = ttk.Frame(self, padding=(14, 6, 14, 4))
        listframe.pack(fill="both", expand=True)
        self.lst = tk.Listbox(listframe, selectmode=tk.EXTENDED, activestyle="dotbox",
                              font=("Consolas", 10))
        sb = ttk.Scrollbar(listframe, orient="vertical", command=self.lst.yview)
        self.lst.configure(yscrollcommand=sb.set)
        self.lst.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        if _DND:
            self.lst.drop_target_register(DND_FILES)
            self.lst.dnd_bind("<<Drop>>", self.on_drop)

        # 进度区：总进度 + 当前文件随动百分比
        progframe = ttk.Frame(self, padding=(14, 8, 14, 2))
        progframe.pack(fill="x")
        row1 = ttk.Frame(progframe); row1.pack(fill="x")
        self.total_label = ttk.Label(row1, text="总进度", width=14)
        self.total_label.pack(side="left")
        self.pbar = ttk.Progressbar(row1, mode="determinate")
        self.pbar.pack(side="left", fill="x", expand=True)
        self.total_pct = ttk.Label(row1, text="0%", width=7, anchor="e")
        self.total_pct.pack(side="left", padx=(8, 0))
        row2 = ttk.Frame(progframe); row2.pack(fill="x", pady=(4, 0))
        ttk.Label(row2, text="当前文件", width=14).pack(side="left")
        self.fbar = ttk.Progressbar(row2, mode="determinate")
        self.fbar.pack(side="left", fill="x", expand=True)
        self.file_pct = ttk.Label(row2, text="0%", width=7, anchor="e")
        self.file_pct.pack(side="left", padx=(8, 0))
        self.status = ttk.Label(progframe, text="就绪", foreground="#444")
        self.status.pack(anchor="w", pady=(4, 0))

        logframe = ttk.Frame(self, padding=(14, 2, 14, 2))
        logframe.pack(fill="both", expand=False)
        self.log = tk.Text(logframe, height=8, font=("Consolas", 9), state="disabled",
                           background="#f6f6f4", relief="flat")
        self.log.pack(fill="x")

        foot = ttk.Frame(self, padding=(10, 2, 14, 8))
        foot.pack(fill="x", side="bottom")
        ttk.Label(foot, text=AUTHOR, foreground="#999",
                  font=("Microsoft YaHei", 9)).pack(side="right")

    def show_help(self):
        win = tk.Toplevel(self)
        win.title("使用说明  " + AUTHOR)
        win.geometry("640x560")
        win.transient(self)
        try:
            if self._icon_img:
                win.iconphoto(True, self._icon_img)
        except Exception:
            pass
        txt = tk.Text(win, wrap="word", font=("Microsoft YaHei", 10), padx=14, pady=12,
                      relief="flat", background="#fbfaf7")
        txt.insert("1.0", HELP_TEXT)
        txt.configure(state="disabled")
        txt.pack(fill="both", expand=True, side="left")
        sb = ttk.Scrollbar(win, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        ttk.Button(win, text="知道了", command=win.destroy).pack(pady=8, side="bottom")
        win.grab_set()

    # ---------- 文件列表 ----------
    def add_files(self):
        paths = filedialog.askopenfilenames(title="选择文件")
        self._add(list(paths))

    def on_drop(self, event):
        raw = self.tk.splitlist(event.data)
        paths = []
        for p in raw:
            p = p.strip("{}")
            if os.path.isdir(p):
                for root, _, fs in os.walk(p):
                    for f in fs:
                        paths.append(os.path.join(root, f))
            elif os.path.isfile(p):
                paths.append(p)
        self._add(paths)

    def _head(self, p, n=4):
        try:
            with open(p, "rb") as f:
                return f.read(n)
        except Exception:
            return b""

    def _add(self, paths):
        for p in paths:
            if p not in self.files:
                self.files.append(p)
                low = p.lower()
                if low.endswith(".csv"):
                    tag = "CSV"
                elif ec.is_encrypted(self._head(p)):
                    tag = "加密"
                elif up.is_ue_package(self._head(p, 16)):
                    tag = "UE包"
                else:
                    tag = "明文"
                self.lst.insert(tk.END, f"[{tag}] {p}")

    def clear_files(self):
        self.files.clear(); self.lst.delete(0, tk.END)

    def remove_selected(self):
        for i in reversed(self.lst.curselection()):
            self.lst.delete(i); del self.files[i]

    def _log(self, msg):
        self.log.configure(state="normal")
        self.log.insert(tk.END, msg + "\n")
        self.log.see(tk.END)
        self.log.configure(state="disabled")

    # ---------- 输出路径 ----------
    def _crypto_out(self, src, encrypt):
        d = os.path.dirname(src); base = os.path.basename(src)
        if encrypt:
            return os.path.join(d, base + ".enc")
        low = base.lower()
        if low.endswith(".dec") or low.endswith(".enc"):
            return os.path.join(d, base[:-4])
        return os.path.join(d, base + ".out")

    def _csv_out(self, src):
        return src + "_名称表.csv"

    # ---------- 进度（线程安全，时间节流） ----------
    def _set_total(self, done, total):
        if total:
            pct = done * 100 // total
            self.pbar.configure(maximum=total, value=done)
            self.total_pct.configure(text=f"{pct}%")

    def _set_file(self, frac):
        frac = max(0.0, min(1.0, frac))
        self.fbar.configure(maximum=100, value=frac * 100)
        self.file_pct.configure(text=f"{frac*100:5.1f}%")

    # ---------- 处理 ----------
    def run(self, mode):
        if self.busy:
            return
        if not self.files:
            messagebox.showinfo("提示", "请先添加或拖入文件。")
            return
        self.busy = True
        threading.Thread(target=self._worker, args=(list(self.files), mode), daemon=True).start()

    def _worker(self, files, mode):
        total = len(files)
        self.after(0, lambda: self.pbar.configure(maximum=total, value=0))
        self.after(0, self.total_pct.configure, {"text": "0%"})
        ok_n = fail_n = skip_n = 0

        # 自动模式：CSV 不是加密对象，先走“回填+加密”，并记录其配对资源包，
        # 避免同批的 .u.out 又被当成普通文件再加密出一个无用副本。
        consumed_pkgs = set()
        ordered = list(files)
        if mode == "auto":
            csvs = [p for p in ordered if p.lower().endswith(".csv")]
            others = [p for p in ordered if not p.lower().endswith(".csv")]
            ordered = csvs + others
            done0 = 0
            for csvp in csvs:
                name = os.path.basename(csvp)
                st, pkg, info = self._backfill_one(csvp, done0 + 1, total)
                if st == "ok":
                    ok_n += 1
                    if pkg:
                        consumed_pkgs.add(os.path.normcase(os.path.abspath(pkg)))
                    self.after(0, self._log, f"[回填] {name}：{info}")
                elif st == "skip":
                    skip_n += 1
                    self.after(0, self._log, f"[跳过] {name}：{info}")
                else:
                    fail_n += 1
                    self.after(0, self._log, f"[失败] {name}：{info}")
                done0 += 1
                self._finish_file(done0, total)

        for fpos, path in enumerate(ordered, 1):
            name = os.path.basename(path)
            is_csv = path.lower().endswith(".csv")
            try:
                if is_csv:
                    if mode == "auto":
                        continue   # 已在上面统一回填
                    if mode == "parse":
                        raise ec.EOSError("CSV 是已解析出的文本表，无需再次解析；要改文字请编辑后用“CSV回填+加密”")
                    raise ec.EOSError("CSV 不是加解密对象：请编辑后用“CSV回填+加密”，不要直接加密/解密")

                if os.path.normcase(os.path.abspath(path)) in consumed_pkgs:
                    skip_n += 1
                    self.after(0, self._set_file, 1.0)
                    self.after(0, self._log,
                               f"[跳过] {name}：其名称表 CSV 已完成回填，无需单独加密")
                    self._finish_file(fpos, total)
                    continue

                data = open(path, "rb").read()

                if mode == "parse":
                    self.after(0, self._set_file, 0.0)
                    self.after(0, self.status.configure, {"text": f"[{fpos}/{total}] 解析 {name} …"})
                    self._do_parse(path, data, file_frac=self._file_frac_writer(name))
                    ok_n += 1
                    self._finish_file(fpos, total)
                    continue

                enc_flag = ec.is_encrypted(data)
                if mode == "auto":
                    do_enc = not enc_flag
                else:
                    do_enc = (mode == "enc")
                if do_enc and enc_flag:
                    raise ec.EOSError("文件已是加密格式，无需加密")
                if (not do_enc) and (not enc_flag):
                    raise ec.EOSError("这个文件没有加密，无法解密（可改用自动处理）")

                self.after(0, self.status.configure,
                           {"text": f"[{fpos}/{total}] {'加密' if do_enc else '解密'} {name} …"})
                self.after(0, self._set_file, 0.0)
                nbytes = len(data)

                last = [0.0]
                def prog(done, blocks, nbytes=nbytes, nm=name):
                    frac = (done / blocks) if blocks else 1.0
                    now = time.time()
                    # 约 50ms 节流一次，保证大文件随动又不刷爆 UI
                    if frac >= 1.0 or now - last[0] >= 0.05:
                        last[0] = now
                        self.after(0, self._set_file, frac)
                        if frac < 1.0:
                            self.after(0, self.status.configure,
                                       {"text": f"{nm}  {frac*100:5.1f}%"})

                result = ec.encrypt_bytes(data, prog) if do_enc else ec.decrypt_bytes(data, prog)
                outp = self._crypto_out(path, do_enc)
                with open(outp, "wb") as f:
                    f.write(result)
                self.after(0, self._set_file, 1.0)
                self.after(0, self._log,
                           f"[OK] {'加密' if do_enc else '解密'} {name} -> {os.path.basename(outp)} ({len(result):,}B)")

                if (not do_enc) and self.auto_parse.get() and up.is_ue_package(result):
                    self._do_parse(outp, result, already_logged=True,
                                   file_frac=self._file_frac_writer(os.path.basename(outp)))
                ok_n += 1
            except Exception as e:
                fail_n += 1
                self.after(0, self._log, f"[失败] {name}: {e}")
            self._finish_file(fpos, total)
        self.after(0, self.status.configure,
                   {"text": f"完成：成功 {ok_n}，跳过 {skip_n}，失败 {fail_n}"})
        self.after(0, lambda: messagebox.showinfo(
            "完成", f"处理结束。\n成功 {ok_n} 个，跳过 {skip_n} 个，失败 {fail_n} 个。"))
        self.busy = False

    def _finish_file(self, idx, total):
        self.after(0, self._set_total, idx, total)
        self.after(0, self._set_file, 1.0)

    # ---------- CSV 回填 + 加密 ----------
    def run_backfill(self):
        if self.busy:
            return
        csvs = [p for p in self.files if p.lower().endswith(".csv")]
        if not csvs:
            messagebox.showinfo("提示",
                                "请把改好的“名称表.csv”和它对应的解密资源文件(.u.out/.u.dec)\n"
                                "一起添加进列表，再点“CSV回填+加密”。")
            return
        missing = [c for c in csvs if not self._match_package(c, read=False)]
        if missing:
            messagebox.showwarning(
                "缺少对应资源文件",
                "下面的 CSV 找不到同目录下对应的解密资源文件，请把 .u.out / .u.dec 也加进来：\n\n"
                + "\n".join(os.path.basename(m) for m in missing))
            return
        self.busy = True
        threading.Thread(target=self._backfill_worker, args=(csvs,), daemon=True).start()

    def _match_package(self, csv_path, read=True):
        """按同名规则在列表/磁盘上找 CSV 对应的解密资源包；read=True 时读取并解密。"""
        d = os.path.dirname(csv_path)
        base = os.path.basename(csv_path)
        stem = base
        for suf in ("_名称表.csv", ".csv"):
            if stem.lower().endswith(suf):
                stem = stem[: -len(suf)]
                break
        cand_names = []
        if stem:
            cand_names += [stem, stem + ".out", stem + ".dec", stem + ".u.out", stem + ".u.dec"]
        # 列表中优先：同目录、文件名以 stem 开头且不是 csv
        listed = [p for p in self.files
                  if os.path.dirname(p) == d and not p.lower().endswith(".csv")
                  and (not stem or os.path.basename(p).startswith(stem))]
        for p in listed:
            try:
                b = open(p, "rb").read()
            except OSError:
                continue
            if ec.is_encrypted(b):
                b = ec.decrypt_bytes(b)
            if up.is_ue_package(b):
                return (p, b) if read else p
        for nm in cand_names:
            p = os.path.join(d, nm)
            if os.path.isfile(p):
                try:
                    b = open(p, "rb").read()
                except OSError:
                    continue
                if ec.is_encrypted(b):
                    b = ec.decrypt_bytes(b)
                if up.is_ue_package(b):
                    return (p, b) if read else p
        return None

    def _backfill_worker(self, csvs):
        total = len(csvs)
        self.after(0, lambda: self.pbar.configure(maximum=total, value=0))
        self.after(0, self.total_pct.configure, {"text": "0%"})
        ok_n = fail_n = skip_n = 0
        for ci, csvp in enumerate(csvs, 1):
            st, _pkg, info = self._backfill_one(csvp, ci, total)
            name = os.path.basename(csvp)
            if st == "ok":
                ok_n += 1
                self.after(0, self._log, f"[回填] {name}：{info}")
            elif st == "skip":
                skip_n += 1
                self.after(0, self._log, f"[跳过] {name}：{info}")
            else:
                fail_n += 1
                self.after(0, self._log, f"[失败] {name}：{info}")
            self._finish_file(ci, total)
        self.after(0, self.status.configure,
                   {"text": f"回填完成：成功 {ok_n}，跳过 {skip_n}，失败 {fail_n}"})
        self.after(0, lambda: messagebox.showinfo(
            "完成", f"CSV 回填结束。\n成功 {ok_n} 个，跳过 {skip_n} 个，失败 {fail_n} 个。\n"
                    f"加密结果为“_回填.u”，可直接放到客户端对应位置使用。"))
        self.busy = False

    def _backfill_one(self, csvp, ci, total):
        """处理单个 CSV：配对资源包 -> 回填重建 -> 加密。
        返回 (状态, 配对包路径|None, 信息)；状态为 ok / skip / error。不弹窗、不改 busy。"""
        name = os.path.basename(csvp)
        pkg_path = None
        try:
            self.after(0, self._set_file, 0.0)
            self.after(0, self.status.configure,
                       {"text": f"[{ci}/{total}] 配对资源包 {name} …"})
            matched = self._match_package(csvp)
            if not matched:
                return "error", None, "找不到该 CSV 对应的解密资源文件（.u.out/.u.dec）"
            pkg_path, data = matched
            pkg_name = os.path.basename(pkg_path)

            self.after(0, self.status.configure,
                       {"text": f"[{ci}/{total}] 回填 {name} …"})
            self.after(0, self._set_file, 0.15)
            patched, st = upa.patch_from_csv(data, csvp)
            self.after(0, self._set_file, 0.6)

            d = os.path.dirname(csvp)
            base = pkg_name
            for suf in (".u.out", ".u.dec", ".out", ".dec"):
                if base.lower().endswith(suf):
                    base = base[: -len(suf)]
                    break
            if base.lower().endswith(".u"):
                base = base[:-2]
            dec_out = os.path.join(d, base + "_回填.u.out")
            enc_out = os.path.join(d, base + "_回填.u")
            with open(dec_out, "wb") as f:
                f.write(patched)

            self.after(0, self.status.configure,
                       {"text": f"[{ci}/{total}] 加密 {os.path.basename(enc_out)} …"})
            nbytes = len(patched)
            last2 = [0.0]
            def eprog(done, blocks, nb=nbytes):
                frac = (done / blocks) if blocks else 1.0
                now = time.time()
                if frac >= 1.0 or now - last2[0] >= 0.05:
                    last2[0] = now
                    self.after(0, self._set_file, 0.6 + frac * 0.4)
            enc = ec.encrypt_bytes(patched, eprog)
            with open(enc_out, "wb") as f:
                f.write(enc)

            self.after(0, self._set_file, 1.0)
            return "ok", pkg_path, (f"{name} + {pkg_name}：改 {st['changed']} 处，"
                                    f"长度变化 {st['delta']:+d}B -> {os.path.basename(enc_out)}")
        except up.UPackageError as e:
            msg = str(e)
            if ("无需回填" in msg) or ("没有检测到" in msg):
                self.after(0, self._set_file, 1.0)
                return "skip", pkg_path, msg + "（未生成文件）"
            return "error", pkg_path, msg
        except Exception as e:
            return "error", pkg_path, f"{type(e).__name__}: {e}"

    def _file_frac_writer(self, name):
        last = [0.0]
        def cb(done, totaln):
            frac = (done / totaln) if totaln else 1.0
            now = time.time()
            if frac >= 1.0 or now - last[0] >= 0.05:
                last[0] = now
                self.after(0, self._set_file, frac)
                if frac < 1.0:
                    self.after(0, self.status.configure,
                               {"text": f"{name} 解析 {frac*100:5.1f}%"})
        return cb

    def _do_parse(self, path, data, already_logged=False, file_frac=None):
        """第 2 层：UE 包(.u.dec)名称表导出 CSV；data 若加密则先解密。"""
        name = os.path.basename(path)
        if ec.is_encrypted(data):
            self.after(0, self._log, f"[..] {name} 为加密文件，先解密再解析…")
            nbytes = len(data); last = [0.0]
            def cprog(d, b):
                frac = d / b if b else 1.0
                if frac >= 1 or time.time() - last[0] >= 0.05:
                    last[0] = time.time(); self.after(0, self._set_file, frac)
            data = ec.decrypt_bytes(data, cprog)
        if not up.is_ue_package(data):
            raise up.UPackageError("这个文件无法导出文本表（仅 .u 资源文件支持，配置文件无需此操作）")
        csvp = self._csv_out(path)
        info = up.export_csv(data, csvp, "auto", file_frac)
        msg = (f"[CSV] {name} -> {os.path.basename(csvp)} | "
               f"{info['name_count']:,} 名称 / 中文 {info['cjk_count']:,} / 宽字符 {info['wide_count']:,} "
               f"({info['lang']})")
        self.after(0, self._log, msg)
        self.after(0, self._set_file, 1.0)
        if not already_logged:
            self.after(0, self.status.configure, {"text": f"已生成 {os.path.basename(csvp)}"})


if __name__ == "__main__":
    App().mainloop()
