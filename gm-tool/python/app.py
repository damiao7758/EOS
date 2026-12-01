# -*- coding: utf-8 -*-
# by:damiao
"""EOS 70级 GM 工具 - tkinter 主界面  (by:damiao)"""
import os
import queue
import re
import sys
import threading
import traceback

import tkinter as tk
from tkinter import ttk, messagebox, filedialog

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import corebridge
from db import GameDatabase, WebDatabase, DbError, JOB_NAMES
from gm_commands import GM_COMMANDS, CATEGORIES
from gamedata import GameData

APP_TITLE = 'EOS 70级 GM 工具  -  by:damiao'


def app_dir():
    """资源所在目录。
    - Nuitka onefile: 用户数据(ITEM.txt)放在 exe 同目录(sys.argv[0])
    - 普通 Python: 脚本所在目录(__file__)
    内置数据(buffs/regions)由 gamedata 用 __file__ / __compiled__ 处理。"""
    if '__compiled__' in globals() or '__compiled__' in dir(__import__('builtins')):
        try:
            return os.path.dirname(os.path.abspath(sys.argv[0]))
        except Exception:
            pass
    return os.path.dirname(os.path.abspath(__file__))


ITEM_FILE = os.path.join(app_dir(), 'ITEM.txt')


def resource_path(name):
    """内置资源(随 Nuitka 打包)路径: onefile 解压目录优先, 回退脚本目录。"""
    candidates = []
    try:
        import __compiled__  # noqa: F401
        candidates.append(os.path.dirname(os.path.abspath(sys.argv[0])))
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])),
                                       'EOS_GM_Tool_70'))
    except ImportError:
        pass
    candidates.append(os.path.dirname(os.path.abspath(__file__)))
    for d in candidates:
        p = os.path.join(d, name)
        if os.path.exists(p):
            return p
    return os.path.join(candidates[-1], name)


ICON_PNG = resource_path('app.png')


def run_async(parent, task, on_success, on_error=None):
    """后台线程执行 DB 任务。线程内绝不触碰 Tk, 只把回调放进队列,
    由主线程的轮询统一取出执行, 避免 'main thread is not in main loop'。"""
    q = parent._uiq

    def work():
        try:
            result = task()
            q.put(lambda: on_success(result))
        except Exception as e:
            def fail(exc=e):
                if on_error is not None:
                    on_error(exc)
                else:
                    messagebox.showerror('错误', f'{exc}')
            q.put(fail)
    threading.Thread(target=work, daemon=True).start()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.geometry('1380x760')
        self.minsize(1260, 680)
        self._app_icon = None
        self._set_window_icon(self)

        self.gdb = None
        self.wdb = None
        self.gdata = GameData()  # buff/region 静态翻译
        self.items = []          # [(id:int, desc:str)]
        self.account_names = []  # 当前搜索到的账号
        self.chars = []          # 当前账号下角色
        self.cur_char = None     # 当前选中角色 detail

        self._uiq = queue.Queue()
        self._pump_uiq()

        self._build_conn()
        self._build_main()
        self._build_status()

    def _pump_uiq(self):
        """主线程定时执行后台线程投递回来的 UI 回调。"""
        try:
            while True:
                cb = self._uiq.get_nowait()
                try:
                    cb()
                except Exception:
                    traceback.print_exc()
        except queue.Empty:
            pass
        self.after(40, self._pump_uiq)

    def _set_window_icon(self, win):
        """把窗口左上角默认的 Tk 羽毛图标换成小猫。PNG 失败则静默回退默认。"""
        try:
            if self._app_icon is None and os.path.exists(ICON_PNG):
                self._app_icon = tk.PhotoImage(file=ICON_PNG)
            if self._app_icon is not None:
                win.iconphoto(True, self._app_icon)
        except Exception:
            traceback.print_exc()

    # ------------------------------------------------------------------ UI
    def _build_conn(self):
        # 顶栏: 左侧标题, 右上角说明按钮(不易被注意/去除)
        top = ttk.Frame(self)
        top.pack(fill='x', padx=8, pady=(8, 0))
        ttk.Label(top, text='EOS 70级 GM 工具',
                  font=('Microsoft YaHei UI', 11, 'bold')).pack(side='left')
        ttk.Button(top, text='说明 / 使用帮助', command=self.show_help).pack(side='right')

        frm = ttk.LabelFrame(self, text='数据库连接')
        frm.pack(fill='x', padx=8, pady=(4, 4))

        # SQL Server
        sql = ttk.Frame(frm)
        sql.pack(fill='x', padx=6, pady=4)
        ttk.Label(sql, text='SQL Server(GameDB/SessionDB)').grid(row=0, column=0, sticky='w')
        self.s_host = tk.StringVar(value='127.0.0.1')
        self.s_user = tk.StringVar(value='sa')
        self.s_pwd = tk.StringVar(value=corebridge.sql_password())
        for i, (lbl, var, w) in enumerate([('地址', self.s_host, 150),
                                          ('账号', self.s_user, 110),
                                          ('密码', self.s_pwd, 120)]):
            ttk.Label(sql, text=lbl).grid(row=0, column=1 + i * 2, padx=(10, 2))
            e = ttk.Entry(sql, textvariable=var, width=w and 18, show='*' if lbl == '密码' else '')
            e.grid(row=0, column=2 + i * 2, sticky='w')
        self.btn_sql = ttk.Button(sql, text='连接', command=self.toggle_sql)
        self.btn_sql.grid(row=0, column=8, padx=10)
        self.lbl_sql = ttk.Label(sql, text='未连接', foreground='red')
        self.lbl_sql.grid(row=0, column=9, sticky='w')

        # MySQL
        my = ttk.Frame(frm)
        my.pack(fill='x', padx=6, pady=(0, 6))
        ttk.Label(my, text='MySQL(网页账号/灵魂币)').grid(row=0, column=0, sticky='w')
        self.m_host = tk.StringVar(value='127.0.0.1')
        self.m_user = tk.StringVar(value='root')
        self.m_pwd = tk.StringVar(value=corebridge.mysql_password())
        for i, (lbl, var) in enumerate([('地址', self.m_host),
                                        ('账号', self.m_user),
                                        ('密码', self.m_pwd)]):
            ttk.Label(my, text=lbl).grid(row=0, column=1 + i * 2, padx=(10, 2))
            ttk.Entry(my, textvariable=var, width=18,
                      show='*' if lbl == '密码' else '').grid(row=0, column=2 + i * 2, sticky='w')
        self.btn_my = ttk.Button(my, text='连接', command=self.toggle_my)
        self.btn_my.grid(row=0, column=8, padx=10)
        self.lbl_my = ttk.Label(my, text='未连接', foreground='red')
        self.lbl_my.grid(row=0, column=9, sticky='w')

    def _build_main(self):
        body = ttk.Panedwindow(self, orient='horizontal')
        body.pack(fill='both', expand=True, padx=8, pady=4)

        # 左: 账号/角色 + 物品
        left = ttk.Frame(body)
        body.add(left, weight=3)

        acct = ttk.LabelFrame(left, text='账号 / 角色 (SQL Server)')
        acct.pack(fill='x', pady=(0, 4))
        row = ttk.Frame(acct)
        row.pack(fill='x', padx=6, pady=4)
        ttk.Label(row, text='账号:').pack(side='left')
        self.var_acct = tk.StringVar()
        self.cmb_acct = ttk.Combobox(row, textvariable=self.var_acct, width=20)
        self.cmb_acct.pack(side='left', padx=4)
        self.cmb_acct.bind('<<ComboboxSelected>>', lambda e: self.on_account_pick())
        self.ent_acctq = ttk.Entry(row, width=16)
        self.ent_acctq.pack(side='left', padx=(8, 2))
        self.ent_acctq.insert(0, '')
        self.ent_acctq.bind('<Return>', lambda e: self.search_account())
        ttk.Button(row, text='搜索', width=6, command=self.search_account).pack(side='left')
        ttk.Button(row, text='重置', width=6, command=self.reset_account).pack(side='left', padx=(2, 4))
        ttk.Button(row, text='刷新', width=6, command=self.refresh).pack(side='left')

        row2 = ttk.Frame(acct)
        row2.pack(fill='x', padx=6, pady=(0, 4))
        ttk.Label(row2, text='角色:').pack(side='left')
        self.var_char = tk.StringVar()
        self.cmb_char = ttk.Combobox(row2, state='readonly', width=24)
        self.cmb_char.pack(side='left', padx=4)
        self.cmb_char.bind('<<ComboboxSelected>>', lambda e: self.on_char_pick())
        self.lbl_charinfo = ttk.Label(row2, text='', foreground='#0050a0')
        self.lbl_charinfo.pack(side='left', padx=10)

        # 物品区
        itemf = ttk.LabelFrame(left, text='物品 (ITEM.txt)')
        itemf.pack(fill='both', expand=True)
        ir = ttk.Frame(itemf)
        ir.pack(fill='x', padx=6, pady=4)
        ttk.Button(ir, text='载入 ITEM.txt', command=self.load_items).pack(side='left')
        self.lbl_itemcnt = ttk.Label(ir, text='0 条')
        self.lbl_itemcnt.pack(side='left', padx=8)
        ttk.Label(ir, text='过滤:').pack(side='left')
        self.var_itemfilter = tk.StringVar()
        self.var_itemfilter.trace_add('write', lambda *a: self.filter_items())
        ttk.Entry(ir, textvariable=self.var_itemfilter, width=18).pack(side='left', padx=4)

        ib = ttk.Frame(itemf)
        ib.pack(fill='both', expand=True, padx=6, pady=(0, 6))
        self.lst_items = tk.Listbox(ib, exportselection=False)
        sb = ttk.Scrollbar(ib, orient='vertical', command=self.lst_items.yview)
        self.lst_items.configure(yscrollcommand=sb.set)
        self.lst_items.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.lst_items.bind('<<ListboxSelect>>', lambda e: self.on_item_pick())
        self.var_selected_item = tk.StringVar(value='')
        hint = ttk.Label(itemf, textvariable=self.var_selected_item, foreground='#006000')
        hint.pack(fill='x', padx=6, pady=(0, 4))

        # 右: 选项卡
        right = ttk.Frame(body)
        body.add(right, weight=4)
        self.nb = ttk.Notebook(right)
        self.nb.pack(fill='both', expand=True)
        self._tab_send()
        self._tab_mail()
        self._tab_char()
        self._tab_buff()
        self._tab_warp()
        self._tab_ban()
        self._tab_web()
        self._tab_gmcmd()

    def _tab_send(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text='发物品/金币')
        pad = ttk.Frame(f)
        pad.pack(fill='both', expand=True, padx=10, pady=10)

        ttk.Label(pad, text='物品ID:').grid(row=0, column=0, sticky='w', pady=4)
        self.var_item_id = tk.StringVar()
        ttk.Entry(pad, textvariable=self.var_item_id, width=16).grid(row=0, column=1, sticky='w')

        ttk.Label(pad, text='数量:').grid(row=1, column=0, sticky='w', pady=4)
        self.var_item_qty = tk.StringVar(value='1')
        ttk.Entry(pad, textvariable=self.var_item_qty, width=16).grid(row=1, column=1, sticky='w')

        ttk.Button(pad, text='发入背包', command=self.do_send_bag).grid(
            row=2, column=0, columnspan=2, pady=14, sticky='w')
        ttk.Label(pad, text='物品直接写入角色背包: 初始30格 + 已拥有的最多4个扩展背包(每个10格)。\n'
                            '发送前检测各包空闲格, 自动堆叠/跨包分槽, 装备带耐久; 全满会提示清理。\n'
                            '角色在线时发放后请小退重登刷新(切图不刷新); 金币在“角色/GM/货币”页增减。',
                  foreground='gray', justify='left').grid(
            row=3, column=0, columnspan=3, sticky='w')

    def _tab_mail(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text='邮件(清理)')
        top = ttk.Frame(f)
        top.pack(fill='x', padx=10, pady=(10, 4))
        ttk.Button(top, text='加载当前角色邮件', command=self.do_load_posts).pack(side='left')
        ttk.Button(top, text='删除选中邮件', command=self.do_delete_post).pack(side='left', padx=8)
        self.lbl_postcnt = ttk.Label(top, text='', foreground='#0050a0')
        self.lbl_postcnt.pack(side='left', padx=10)
        ttk.Label(f, foreground='#a04000',
                  text='用于删除发错/打不开的邮件: 删除为硬删除, 会一并清掉附件物品, 不可恢复。'
                  ).pack(fill='x', padx=10)

        bf = ttk.Frame(f)
        bf.pack(fill='both', expand=True, padx=10, pady=6)
        cols = ('pid', 'ptype', 'psender', 'ptitle', 'pmoney', 'pitem', 'ptime', 'pdel')
        self.tree_post = ttk.Treeview(bf, columns=cols, show='headings', selectmode='browse')
        heads = [('pid', 'ID', 60), ('ptype', '类型', 60), ('psender', '发件人', 130),
                 ('ptitle', '标题', 240), ('pmoney', '金币', 80),
                 ('pitem', '附件', 60), ('ptime', '发送时间', 150), ('pdel', '已删', 50)]
        for c, t, w in heads:
            self.tree_post.heading(c, text=t)
            self.tree_post.column(c, width=w, anchor='w')
        sb = ttk.Scrollbar(bf, orient='vertical', command=self.tree_post.yview)
        self.tree_post.configure(yscrollcommand=sb.set)
        self.tree_post.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self._posts = []

    def _sender_label(self, t):
        return {0: '0无', 1: '1消息', 2: '2普通', 3: '3手机',
                4: '4系统', 5: '5系统2', 6: '6GM'}.get(int(t), str(t))

    def do_load_posts(self):
        if not self.require_char():
            return
        cid = self.cur_char['char_id']
        run_async(self, lambda: self.gdb.list_posts(cid), self._on_posts)

    def _on_posts(self, rows):
        self._posts = rows
        self.tree_post.delete(*self.tree_post.get_children())
        for r in rows:
            ts = r['send_time'].strftime('%Y-%m-%d %H:%M:%S') if r['send_time'] else ''
            self.tree_post.insert(
                '', 'end', iid=str(r['post_id']),
                values=(r['post_id'], self._sender_label(r['sender_type']),
                        r['sender_name'], r['title'], r['money'],
                        '有' if r['item_type'] == 2 else '', ts,
                        '是' if r['deleted'] else ''))
        self.lbl_postcnt.configure(text=f'{self.cur_char["name"]} 共 {len(rows)} 封')

    def do_delete_post(self):
        sel = self.tree_post.selection()
        if not sel:
            messagebox.showwarning('提示', '请先在列表中选中一封邮件')
            return
        pid = int(sel[0])
        if not messagebox.askyesno('确认删除', f'确定硬删除邮件 ID={pid} 吗?\n'
                                              '附件物品会一并删除且不可恢复。'):
            return
        cid = self.cur_char['char_id']

        def done(n):
            messagebox.showinfo('已删除', f'邮件 {pid} 已删除(清理附件 {n} 件)')
            self.do_load_posts()
        run_async(self, lambda: self.gdb.delete_post(cid, pid), done)

    def _tab_char(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text='角色/GM/货币')
        pad = ttk.Frame(f)
        pad.pack(fill='both', expand=True, padx=10, pady=10)

        # GM 权限
        g = ttk.LabelFrame(pad, text='GM(builder)权限')
        g.pack(fill='x', pady=(0, 8))
        ttk.Button(g, text='设为 GM', width=12,
                   command=lambda: self.do_set_builder(1)).pack(side='left', padx=6, pady=6)
        ttk.Button(g, text='取消 GM', width=12,
                   command=lambda: self.do_set_builder(0)).pack(side='left', padx=6)
        ttk.Label(g, text='设置后该角色即为 GM, 可在聊天框使用 GM 命令').pack(side='left', padx=10)

        # 金币
        m = ttk.LabelFrame(pad, text='金币(角色, 增量 可正可负)')
        m.pack(fill='x', pady=(0, 8))
        self.var_add_money = tk.StringVar(value='100000')
        ttk.Entry(m, textvariable=self.var_add_money, width=16).pack(side='left', padx=6, pady=6)
        ttk.Button(m, text='增加', width=8,
                   command=lambda: self.do_add_money(1)).pack(side='left', padx=4)
        ttk.Button(m, text='扣减', width=8,
                   command=lambda: self.do_add_money(-1)).pack(side='left', padx=4)

        # 游戏内灵魂币
        s = ttk.LabelFrame(pad, text='游戏内灵魂币(角色, 增量 可正可负)')
        s.pack(fill='x', pady=(0, 8))
        r1 = ttk.Frame(s); r1.pack(fill='x', padx=6, pady=(6, 2))
        self.var_add_soul = tk.StringVar(value='1000')
        ttk.Entry(r1, textvariable=self.var_add_soul, width=14).pack(side='left')
        ttk.Button(r1, text='增加', width=7,
                   command=lambda: self.do_add_soul(1)).pack(side='left', padx=4)
        ttk.Button(r1, text='扣减', width=7,
                   command=lambda: self.do_add_soul(-1)).pack(side='left', padx=4)
        ttk.Label(r1, text='调 EWM_UpdateSoulMoney', foreground='gray').pack(side='left', padx=8)
        r2 = ttk.Frame(s); r2.pack(fill='x', padx=6, pady=(0, 6))
        self.var_soul_sync = tk.BooleanVar(value=False)
        ttk.Checkbutton(r2, text='同时同步网页 balance(需填网页账号, 两套系统无自动关联)',
                        variable=self.var_soul_sync,
                        command=self._toggle_soul_sync).pack(side='left')
        self.var_soul_web_user = tk.StringVar()
        self.ent_soul_web_user = ttk.Entry(r2, textvariable=self.var_soul_web_user,
                                           width=18, state='disabled')
        self.ent_soul_web_user.pack(side='left', padx=6)

        # 角色信息
        i = ttk.LabelFrame(pad, text='角色信息')
        i.pack(fill='both', expand=True)
        self.txt_char = tk.Text(i, height=8, state='disabled', wrap='word')
        self.txt_char.pack(fill='both', expand=True, padx=6, pady=6)

    def _toggle_soul_sync(self):
        st = 'normal' if self.var_soul_sync.get() else 'disabled'
        self.ent_soul_web_user.configure(state=st)

    def _tab_buff(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text='BUFF')
        pw = ttk.Panedwindow(f, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=8, pady=8)

        # 左: 操作区 + 当前buff
        left = ttk.Frame(pw)
        pw.add(left, weight=1)
        pad = left

        ttk.Label(pad, text='Buff ID:').grid(row=0, column=0, sticky='w', pady=4)
        self.var_buff_id = tk.StringVar()
        ttk.Entry(pad, textvariable=self.var_buff_id, width=14).grid(row=0, column=1, sticky='w')
        self.lbl_buff_name = ttk.Label(pad, text='', foreground='#0050a0')
        self.lbl_buff_name.grid(row=0, column=2, sticky='w', padx=6)
        self.var_buff_id.trace_add('write', lambda *a: self._show_buff_name())

        ttk.Label(pad, text='等级:').grid(row=1, column=0, sticky='w', pady=4)
        self.var_buff_lv = tk.StringVar(value='1')
        ttk.Entry(pad, textvariable=self.var_buff_lv, width=14).grid(row=1, column=1, sticky='w')

        ttk.Label(pad, text='持续(秒,0永久):').grid(row=2, column=0, sticky='w', pady=4)
        self.var_buff_dur = tk.StringVar(value='0')
        ttk.Entry(pad, textvariable=self.var_buff_dur, width=14).grid(row=2, column=1, sticky='w')

        btns = ttk.Frame(pad)
        btns.grid(row=3, column=0, columnspan=3, pady=10, sticky='w')
        ttk.Button(btns, text='添加 BUFF', command=self.do_add_buff).pack(side='left', padx=4)
        ttk.Button(btns, text='去除 BUFF', command=self.do_del_buff).pack(side='left', padx=4)
        ttk.Button(btns, text='刷新当前BUFF', command=self.do_list_buff).pack(side='left', padx=4)

        ttk.Label(pad, text='当前角色已有 BUFF:').grid(row=4, column=0, columnspan=3, sticky='w')
        bf = ttk.Frame(pad)
        bf.grid(row=5, column=0, columnspan=3, sticky='nsew', pady=(2, 6))
        pad.rowconfigure(5, weight=1)
        self.lst_buffs = tk.Listbox(bf, height=8)
        sb1 = ttk.Scrollbar(bf, orient='vertical', command=self.lst_buffs.yview)
        self.lst_buffs.configure(yscrollcommand=sb1.set)
        self.lst_buffs.pack(side='left', fill='both', expand=True)
        sb1.pack(side='right', fill='y')

        # 右: Buff 字典搜索
        self.lbl_buff_dict = ttk.LabelFrame(pw, text='')
        right = self.lbl_buff_dict
        pw.add(right, weight=2)
        sf = ttk.Frame(right)
        sf.pack(fill='x', padx=6, pady=4)
        ttk.Label(sf, text='搜索ID/英文名/中文:').pack(side='left')
        self.var_buff_filter = tk.StringVar()
        self.var_buff_filter.trace_add('write', lambda *a: self.filter_buff_dict())
        ttk.Entry(sf, textvariable=self.var_buff_filter, width=22).pack(side='left', padx=4)
        self.var_buff_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(sf, text='显示全部(含内部/被动)', variable=self.var_buff_all,
                        command=self.filter_buff_dict).pack(side='left', padx=6)
        self._update_buff_dict_title()
        bf2 = ttk.Frame(right)
        bf2.pack(fill='both', expand=True, padx=6, pady=(0, 6))
        cols = ('bid', 'bname', 'blv', 'bcn')
        self.tree_buff = ttk.Treeview(bf2, columns=cols, show='headings')
        for c, t, w in [('bid', 'ID', 70), ('bname', '英文名', 240),
                        ('blv', '最高级', 60), ('bcn', '大意', 120)]:
            self.tree_buff.heading(c, text=t)
            self.tree_buff.column(c, width=w, anchor='w')
        sb2 = ttk.Scrollbar(bf2, orient='vertical', command=self.tree_buff.yview)
        self.tree_buff.configure(yscrollcommand=sb2.set)
        self.tree_buff.pack(side='left', fill='both', expand=True)
        sb2.pack(side='right', fill='y')
        self.tree_buff.bind('<<TreeviewSelect>>', lambda e: self._on_buff_dict_pick())
        self._buff_rows = []
        self.filter_buff_dict()

    def _show_buff_name(self):
        v = self.var_buff_id.get().strip()
        if v.isdigit():
            n = self.gdata.buff_name(v)
            self.lbl_buff_name.configure(text=n)
        else:
            self.lbl_buff_name.configure(text='')

    def _update_buff_dict_title(self):
        show_all = self.var_buff_all.get()
        total = len(self.gdata.all_buffs)
        cast = len(self.gdata.buffs)
        if show_all:
            txt = f'Buff 字典 (全部 {total} 个, 含内部/被动; 可施加增益 {cast} 个)'
        else:
            txt = f'Buff 字典 (可施加增益 {cast} 个 / 全部 {total})'
        self.lbl_buff_dict.configure(text=txt)

    def filter_buff_dict(self):
        show_all = self.var_buff_all.get()
        kw = self.var_buff_filter.get()
        rows = self.gdata.search_buffs(kw, limit=400, show_all=show_all)
        self._buff_rows = rows
        self._update_buff_dict_title()
        self.tree_buff.delete(*self.tree_buff.get_children())
        for bid, name, maxlv, cn in rows:
            self.tree_buff.insert('', 'end', iid=str(bid),
                                  values=(bid, name, maxlv, cn))

    def _on_buff_dict_pick(self):
        sel = self.tree_buff.selection()
        if not sel:
            return
        self.var_buff_id.set(sel[0])

    def _tab_warp(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text='传送点')
        pw = ttk.Panedwindow(f, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=8, pady=8)

        # 左: 操作 + 已开放
        left = ttk.Frame(pw)
        pw.add(left, weight=1)
        pad = left
        ttk.Label(pad, text='区域ID(warp_region):').grid(row=0, column=0, sticky='w', pady=4)
        self.var_warp_region = tk.StringVar()
        ttk.Entry(pad, textvariable=self.var_warp_region, width=12).grid(row=0, column=1, sticky='w')
        self.lbl_warp_name = ttk.Label(pad, text='', foreground='#0050a0')
        self.lbl_warp_name.grid(row=0, column=2, sticky='w', padx=6)
        self.var_warp_region.trace_add('write', lambda *a: self._show_warp_name())

        self.var_warp_area_only = tk.BooleanVar(value=True)
        ttk.Checkbutton(pad, text='字典只看当前角色所在区域(Area)',
                        variable=self.var_warp_area_only,
                        command=self.filter_region_dict).grid(
            row=1, column=0, columnspan=3, sticky='w', pady=2)

        btns = ttk.Frame(pad)
        btns.grid(row=2, column=0, columnspan=3, pady=8, sticky='w')
        ttk.Button(btns, text='开放传送点', command=self.do_add_warp).pack(side='left', padx=4)
        ttk.Button(btns, text='刷新已开放', command=self.do_list_warp).pack(side='left', padx=4)

        ttk.Label(pad, text='该角色已开放:').grid(row=3, column=0, columnspan=3, sticky='w')
        wf = ttk.Frame(pad)
        wf.grid(row=4, column=0, columnspan=3, sticky='nsew', pady=(2, 6))
        pad.rowconfigure(4, weight=1)
        self.lst_warps = tk.Listbox(wf, height=10)
        sb1 = ttk.Scrollbar(wf, orient='vertical', command=self.lst_warps.yview)
        self.lst_warps.configure(yscrollcommand=sb1.set)
        self.lst_warps.pack(side='left', fill='both', expand=True)
        sb1.pack(side='right', fill='y')
        self.lst_warps.bind('<<ListboxSelect>>', lambda e: self._on_warp_open_pick())

        # 右: 区域字典
        right = ttk.LabelFrame(pw, text=f'区域字典 ({len(self.gdata.regions)} 条, 来源 RegionData)')
        pw.add(right, weight=2)
        sf = ttk.Frame(right)
        sf.pack(fill='x', padx=6, pady=4)
        ttk.Label(sf, text='搜索Area/Region/英文名:').pack(side='left')
        self.var_region_filter = tk.StringVar()
        self.var_region_filter.trace_add('write', lambda *a: self.filter_region_dict())
        ttk.Entry(sf, textvariable=self.var_region_filter, width=22).pack(side='left', padx=4)
        rf = ttk.Frame(right)
        rf.pack(fill='both', expand=True, padx=6, pady=(0, 6))
        cols = ('rarea', 'rreg', 'rname')
        self.tree_region = ttk.Treeview(rf, columns=cols, show='headings')
        for c, t, w in [('rarea', 'Area', 60), ('rreg', 'Region', 70),
                        ('rname', '区域英文名', 260)]:
            self.tree_region.heading(c, text=t)
            self.tree_region.column(c, width=w, anchor='w')
        sb2 = ttk.Scrollbar(rf, orient='vertical', command=self.tree_region.yview)
        self.tree_region.configure(yscrollcommand=sb2.set)
        self.tree_region.pack(side='left', fill='both', expand=True)
        sb2.pack(side='right', fill='y')
        self.tree_region.bind('<<TreeviewSelect>>', lambda e: self._on_region_pick())
        self.filter_region_dict()

    def _cur_area(self):
        return self.cur_char['area_id'] if self.cur_char else None

    def _show_warp_name(self):
        v = self.var_warp_region.get().strip()
        if v.isdigit():
            hits = self.gdata.region_name(v)
            if hits:
                self.lbl_warp_name.configure(
                    text='; '.join(f'[A{a}] {n}' for a, _, n in hits[:4]))
            else:
                self.lbl_warp_name.configure(text='(字典无此区域)')
        else:
            self.lbl_warp_name.configure(text='')

    def filter_region_dict(self):
        kw = self.var_region_filter.get()
        area = self._cur_area() if self.var_warp_area_only.get() else None
        rows = self.gdata.search_regions(kw, area=area, limit=400)
        self.tree_region.delete(*self.tree_region.get_children())
        for a, r, n in rows:
            self.tree_region.insert('', 'end', values=(a, r, n))

    def _on_region_pick(self):
        sel = self.tree_region.selection()
        if not sel:
            return
        v = self.tree_region.item(sel[0], 'values')
        self.var_warp_region.set(v[1])

    def _on_warp_open_pick(self):
        sel = self.lst_warps.curselection()
        if not sel:
            return
        txt = self.lst_warps.get(sel[0])
        # 形如 "区域ID: 25  Region_Aurora"
        m = re.search(r'(\d+)', txt)
        if m:
            self.var_warp_region.set(m.group(1))

    def _tab_ban(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text='封停/解封')
        pad = ttk.Frame(f)
        pad.pack(fill='both', expand=True, padx=10, pady=10)

        ttk.Label(pad, text='限制类型:').grid(row=0, column=0, sticky='w', pady=4)
        self.var_rest_type = tk.StringVar(value='1')
        ttk.Combobox(pad, textvariable=self.var_rest_type, width=10,
                     values=['1', '2', '3'], state='readonly').grid(row=0, column=1, sticky='w')
        ttk.Label(pad, text='(1常见为封号, 以服务端定义为准)', foreground='gray').grid(
            row=0, column=2, sticky='w')

        ttk.Label(pad, text='时长(秒):').grid(row=1, column=0, sticky='w', pady=4)
        self.var_rest_dur = tk.StringVar(value='86400')
        ttk.Entry(pad, textvariable=self.var_rest_dur, width=14).grid(row=1, column=1, sticky='w')
        ttk.Label(pad, text='86400=1天, 0需服务端支持', foreground='gray').grid(row=1, column=2, sticky='w')

        btns = ttk.Frame(pad)
        btns.grid(row=2, column=0, columnspan=3, pady=10, sticky='w')
        ttk.Button(btns, text='封停当前角色/账号', command=self.do_add_restriction).pack(side='left', padx=4)
        ttk.Button(btns, text='刷新记录', command=self.do_list_restriction).pack(side='left', padx=4)

        cols = ('rid', 'account', 'char', 'type', 'end')
        self.tree_rest = ttk.Treeview(pad, columns=cols, show='headings', height=8)
        for c, t, w in [('rid', '记录ID', 70), ('account', '账号ID', 120),
                        ('char', '角色ID', 80), ('type', '类型', 60),
                        ('end', '结束时间', 170)]:
            self.tree_rest.heading(c, text=t)
            self.tree_rest.column(c, width=w, anchor='center')
        self.tree_rest.grid(row=3, column=0, columnspan=3, sticky='nsew', pady=6)
        pad.rowconfigure(3, weight=1)
        ttk.Button(pad, text='解除选中记录', command=self.do_del_restriction).grid(
            row=4, column=0, sticky='w', pady=4)

    def _tab_web(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text='网页账号/灵魂币')
        outer = ttk.Frame(f)
        outer.pack(fill='both', expand=True, padx=10, pady=8)

        tip = ttk.Label(
            outer, foreground='#a04000',
            text='说明: 网页账号(MySQL users, 登录器/充值用) 与 游戏账号(SQL Server 数字ID) 是两套独立账号。\n'
                 '这里管理的是网页账号: 注册/改密、网页灵魂币 balance、登录 token。')
        tip.pack(anchor='w', pady=(0, 6))

        # 查询条
        bar = ttk.LabelFrame(outer, text='查询网页账号')
        bar.pack(fill='x', pady=4)
        row = ttk.Frame(bar); row.pack(fill='x', padx=8, pady=6)
        ttk.Label(row, text='网页账号:').pack(side='left')
        self.var_web_user = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.var_web_user, width=24)
        e.pack(side='left', padx=4)
        e.bind('<Return>', lambda ev: self.web_query())
        ttk.Button(row, text='查询', command=self.web_query).pack(side='left')
        ttk.Button(row, text='全部账号', command=self.web_list_all).pack(side='left', padx=6)
        self.lbl_web_info = ttk.Label(bar, text='输入网页账号后点查询(留空点“全部账号”看列表)',
                                      foreground='#0050a0')
        self.lbl_web_info.pack(anchor='w', padx=8, pady=(0, 6))

        body = ttk.Panedwindow(outer, orient='horizontal')
        body.pack(fill='both', expand=True, pady=4)

        # 左: 账号操作
        left = ttk.Frame(body); body.add(left, weight=1)
        a = ttk.LabelFrame(left, text='注册 / 改密')
        a.pack(fill='x', pady=(0, 6))
        ttk.Label(a, text='账号:').grid(row=0, column=0, padx=6, pady=6, sticky='w')
        ttk.Entry(a, textvariable=self.var_web_user, width=18).grid(row=0, column=1, sticky='w')
        ttk.Label(a, text='新密码:').grid(row=1, column=0, padx=6, pady=4, sticky='w')
        self.var_web_pwd = tk.StringVar()
        ttk.Entry(a, textvariable=self.var_web_pwd, width=18, show='*').grid(row=1, column=1, sticky='w')
        ttk.Label(a, text='初始灵魂币:').grid(row=2, column=0, padx=6, pady=4, sticky='w')
        self.var_web_bal0 = tk.StringVar(value='0')
        ttk.Entry(a, textvariable=self.var_web_bal0, width=12).grid(row=2, column=1, sticky='w')
        ttk.Label(a, text='有效时间(天):').grid(row=3, column=0, padx=6, pady=4, sticky='w')
        self.var_web_days = tk.StringVar(value='365')
        ttk.Entry(a, textvariable=self.var_web_days, width=12).grid(row=3, column=1, sticky='w')
        bz = ttk.Frame(a); bz.grid(row=4, column=0, columnspan=2, pady=8)
        ttk.Button(bz, text='注册账号', command=self.web_register).pack(side='left', padx=4)
        ttk.Button(bz, text='重置密码', command=self.web_reset_pwd).pack(side='left', padx=4)
        ttk.Label(a, text='注册即签发该天数内有效的长效登录 token(tokens.date)。\n'
                          '密码哈希=SHA512(密码+盐), 与网页完全一致', foreground='gray',
                  justify='left').grid(
            row=5, column=0, columnspan=2, sticky='w', padx=6, pady=(0, 6))

        b = ttk.LabelFrame(left, text='网页灵魂币 balance')
        b.pack(fill='x', pady=(0, 6))
        br = ttk.Frame(b); br.pack(fill='x', padx=8, pady=6)
        ttk.Label(br, text='余额(绝对值):').pack(side='left')
        self.var_web_bal = tk.StringVar(value='0')
        ttk.Entry(br, textvariable=self.var_web_bal, width=12).pack(side='left', padx=4)
        ttk.Button(br, text='设置', command=self.web_set_balance).pack(side='left', padx=4)
        br2 = ttk.Frame(b); br2.pack(fill='x', padx=8, pady=(0, 6))
        self.var_web_delta = tk.StringVar(value='1000')
        ttk.Label(br2, text='增减量:').pack(side='left')
        ttk.Entry(br2, textvariable=self.var_web_delta, width=10).pack(side='left', padx=4)
        ttk.Button(br2, text='增加', width=6, command=lambda: self.web_adjust(1)).pack(side='left', padx=3)
        ttk.Button(br2, text='扣减', width=6, command=lambda: self.web_adjust(-1)).pack(side='left', padx=3)

        c = ttk.LabelFrame(left, text='登录 Token')
        c.pack(fill='both', expand=True)
        cb = ttk.Frame(c); cb.pack(fill='x', padx=8, pady=6)
        ttk.Button(cb, text='获取/复用 Token', command=self.web_token).pack(side='left')
        ttk.Button(cb, text='复制', command=lambda: self._copy(self.var_web_token.get())).pack(side='left', padx=6)
        self.var_web_token = tk.StringVar()
        ttk.Entry(c, textvariable=self.var_web_token).pack(fill='x', padx=8, pady=(0, 8))

        # 右: 账号列表
        right = ttk.LabelFrame(body, text='网页账号列表(双击填充)')
        body.add(right, weight=1)
        rf = ttk.Frame(right); rf.pack(fill='both', expand=True, padx=6, pady=6)
        cols = ('wid', 'wname', 'wbal', 'wdate')
        self.tree_web = ttk.Treeview(rf, columns=cols, show='headings')
        for c, t, w in [('wid', 'ID', 50), ('wname', '账号', 140),
                        ('wbal', '灵魂币', 90), ('wdate', '注册时间', 160)]:
            self.tree_web.heading(c, text=t)
            self.tree_web.column(c, width=w, anchor='w')
        wsb = ttk.Scrollbar(rf, orient='vertical', command=self.tree_web.yview)
        self.tree_web.configure(yscrollcommand=wsb.set)
        self.tree_web.pack(side='left', fill='both', expand=True)
        wsb.pack(side='right', fill='y')
        self.tree_web.bind('<Double-1>', lambda e: self._on_web_row_pick())

    def _tab_gmcmd(self):
        f = ttk.Frame(self.nb)
        self.nb.add(f, text='GM命令速查')
        top = ttk.Frame(f)
        top.pack(fill='x', padx=8, pady=6)
        ttk.Label(top, text='分类:').pack(side='left')
        self.var_cmd_cat = tk.StringVar(value='全部')
        cats = ['全部'] + CATEGORIES
        cmb = ttk.Combobox(top, textvariable=self.var_cmd_cat, values=cats,
                           state='readonly', width=10)
        cmb.pack(side='left', padx=4)
        cmb.bind('<<ComboboxSelected>>', lambda e: self.filter_cmds())
        ttk.Label(top, text='搜索:').pack(side='left', padx=(12, 0))
        self.var_cmd_q = tk.StringVar()
        self.var_cmd_q.trace_add('write', lambda *a: self.filter_cmds())
        ttk.Entry(top, textvariable=self.var_cmd_q, width=20).pack(side='left', padx=4)
        ttk.Button(top, text='复制选中命令', command=self.copy_cmd).pack(side='right')

        cols = ('cat', 'cmd', 'arg', 'desc')
        self.tree_cmd = ttk.Treeview(f, columns=cols, show='headings')
        for c, t, w in [('cat', '分类', 80), ('cmd', '命令', 150),
                        ('arg', '参数', 220), ('desc', '说明', 320)]:
            self.tree_cmd.heading(c, text=t)
            self.tree_cmd.column(c, width=w, anchor='w')
        sb = ttk.Scrollbar(f, orient='vertical', command=self.tree_cmd.yview)
        self.tree_cmd.configure(yscrollcommand=sb.set)
        self.tree_cmd.pack(side='left', fill='both', expand=True, padx=(8, 0), pady=(0, 8))
        sb.pack(side='right', fill='y', pady=(0, 8), padx=(0, 8))
        self.tree_cmd.bind('<Double-1>', lambda e: self.copy_cmd())
        self._all_cmd_rows = GM_COMMANDS
        self.filter_cmds()
        ttk.Label(f, text='').pack()

    def _build_status(self):
        self.var_status = tk.StringVar(value='就绪。先连接数据库, 并把 ITEM.txt 放到程序同目录后点“载入”。')
        bottom = ttk.Frame(self)
        bottom.pack(fill='x', side='bottom')
        ttk.Label(bottom, textvariable=self.var_status, relief='sunken',
                  anchor='w').pack(side='left', fill='x', expand=True)
        # 右下角固定署名(不易被注意/去除)
        ttk.Label(bottom, text='by:damiao', relief='sunken',
                  foreground='gray').pack(side='right')

    def status(self, msg):
        self.var_status.set(msg)

    # ----------------------------------------------------------- 使用帮助
    def show_help(self):
        help_text = (
            "EOS 70级 GM 工具 使用说明\n\n"
            "1. 连接: 先在顶部连接 SQL Server(游戏库) 与 MySQL(网页库), "
            "默认 127.0.0.1, 状态变绿即可。\n\n"
            "2. 账号角色: 账号框留空点“搜索”列出最近账号; 输入账号可过滤; "
            "“重置”清空选择; “刷新”重拉并保留当前角色。角色下拉切换同账号角色。\n\n"
            "3. 物品: 点“载入 ITEM.txt”后, 在过滤框按ID或中文名搜索, "
            "单击列表选中; 在“发物品/金币”页填数量, 点“发入背包”, "
            "物品直接写入角色背包(自动堆叠/跨包分槽, 装备带耐久)。\n"
            "   初始背包30格, 另支持角色已拥有的最多4个扩展背包(每个10格); "
            "发送前会显示各包空闲格数, 全部满会提示清理, 不会写到背包外。\n"
            "   角色在线时发放后需小退重登角色刷新背包(切地图不刷新)。"
            "金币在“角色/GM/货币”页增减。\n\n"
            "4. 角色/GM/货币: 设为/取消 GM(builder); 增减金币; 增减游戏内灵魂币, "
            "勾选“同步网页balance”并填网页账号可同时改网页余额。\n\n"
            "5. BUFF: 左侧填ID/等级/时长(秒,0永久)增删, “刷新当前BUFF”查看; "
            "右侧 Buff 字典可按ID/英文名/大意搜索, 双击把ID填入。\n\n"
            "6. 传送点: 填区域ID开放/查看; 右侧区域字典默认只显示当前角色所在Area, "
            "双击填充; 名称来自服务端官方英文数据。\n\n"
            "7. 封停/解封: 对当前角色账号加/解限制(类型以服务端定义为准, 时长按秒)。\n\n"
            "8. 网页账号: 管理网页注册/改密、balance 灵魂币、登录token; "
            "网页账号与游戏数字账号是两套独立体系。\n\n"
            "9. GM命令速查: 真实 // 双斜杠命令, 双击复制; 进游戏后角色须是builder"
            "并重新登录, 在任意聊天频道发送(如 //help)。\n\n"
            "注: 所有写库操作仅操作官方现有表/存储过程, 不依赖自建对象。\n\n"
            "by:damiao"
        )
        win = tk.Toplevel(self)
        win.title('使用说明  -  by:damiao')
        win.geometry('640x560')
        win.transient(self)
        self._set_window_icon(win)
        txt = tk.Text(win, wrap='word', padx=12, pady=12,
                      font=('Microsoft YaHei UI', 10))
        txt.insert('1.0', help_text)
        txt.configure(state='disabled')
        txt.pack(fill='both', expand=True, side='left')
        sb = ttk.Scrollbar(win, orient='vertical', command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')

    # ----------------------------------------------------------- 连接
    def toggle_sql(self):
        if self.gdb and self.gdb.connected:
            self.gdb.close()
            self.gdb = None
            self.lbl_sql.configure(text='未连接', foreground='red')
            self.btn_sql.configure(text='连接')
            self.status('SQL Server 已断开')
            return
        d = GameDatabase(host=self.s_host.get().strip(),
                         user=self.s_user.get().strip(),
                         password=self.s_pwd.get())
        self.btn_sql.configure(state='disabled')
        run_async(self, lambda: (d.connect(), d)[1], self._on_sql_up,
                  lambda e: self._on_conn_fail(self.btn_sql, self.lbl_sql, 'SQL Server', e, d))

    def _on_sql_up(self, d):
        self.gdb = d
        self.btn_sql.configure(state='normal', text='断开')
        self.lbl_sql.configure(text='已连接', foreground='green')
        self.status('SQL Server 已连接 (GameDB/SessionDB)')

    def _on_conn_fail(self, btn, lbl, tag, exc, d):
        """连接失败: 关闭半开连接、恢复按钮可点、提示错误。"""
        try:
            d.close()
        except Exception:
            pass
        btn.configure(state='normal', text='连接')
        lbl.configure(text='未连接', foreground='red')
        self.status(f'{tag} 连接失败')
        # DbError 自带中文前缀(如"MySQL 连接失败: ..."), 直接展示
        messagebox.showerror('错误', str(exc))

    def toggle_my(self):
        if self.wdb and self.wdb.connected:
            self.wdb.close()
            self.wdb = None
            self.lbl_my.configure(text='未连接', foreground='red')
            self.btn_my.configure(text='连接')
            self.status('MySQL 已断开')
            return
        d = WebDatabase(host=self.m_host.get().strip(),
                        user=self.m_user.get().strip(),
                        password=self.m_pwd.get())
        self.btn_my.configure(state='disabled')
        run_async(self, lambda: (d.connect(), d)[1], self._on_my_up,
                  lambda e: self._on_conn_fail(self.btn_my, self.lbl_my, 'MySQL', e, d))

    def _on_my_up(self, d):
        self.wdb = d
        self.btn_my.configure(state='normal', text='断开')
        self.lbl_my.configure(text='已连接', foreground='green')
        self.status('MySQL 已连接 (admin_eos_api)')

    def require_sql(self):
        if not (self.gdb and self.gdb.connected):
            messagebox.showwarning('提示', '请先连接 SQL Server')
            return False
        return True

    def require_mysql(self):
        if not (self.wdb and self.wdb.connected):
            messagebox.showwarning('提示', '请先连接 MySQL')
            return False
        return True

    def require_char(self):
        if not self.require_sql():
            return False
        if not self.cur_char:
            messagebox.showwarning('提示', '请先搜索账号并选择角色')
            return False
        return True

    # ----------------------------------------------------------- 账号角色
    def search_account(self):
        if not self.require_sql():
            return
        kw = self.ent_acctq.get().strip()
        # 空关键字 = 列出最近账号
        run_async(self, lambda: self.gdb.find_account(kw), self._on_accounts)

    def reset_account(self):
        """清空搜索框与账号/角色选择, 回到最近账号列表。"""
        self.ent_acctq.delete(0, 'end')
        self.var_acct.set('')
        self.cmb_acct['values'] = []
        self.account_names = []
        self.cmb_char['values'] = []
        self.cmb_char.set('')
        self.chars = []
        self.cur_char = None
        self.lbl_charinfo.configure(text='')
        self.var_selected_item.set('')
        self.status('已重置, 点搜索可列出最近账号')

    def _on_accounts(self, rows):
        self.account_names = rows
        vals = [f"{r['name']}  (ID:{r['id']})" for r in rows]
        self.cmb_acct['values'] = vals
        if vals:
            self.cmb_acct.current(0)
            self.on_account_pick()
        else:
            self.cmb_acct.set('')
            self.cmb_char['values'] = []
            self.status('未找到账号')

    def on_account_pick(self):
        idx = self.cmb_acct.current()
        if idx < 0 or idx >= len(self.account_names):
            return
        name = self.account_names[idx]['name']
        self.var_acct.set(self.cmb_acct['values'][idx])
        run_async(self, lambda: self.gdb.list_chars(name), self._on_chars)

    def _on_chars(self, rows):
        self.chars = rows
        vals = [f"{r['name']}  (Lv.{r['lev']} {JOB_NAMES.get(r['job'], r['job'])})"
                for r in rows]
        self.cmb_char['values'] = vals
        if vals:
            self.cmb_char.current(0)
            self.on_char_pick()
        else:
            self.cmb_char.set('')
            self.cur_char = None
            self.status('该账号下无未删除角色')

    def on_char_pick(self):
        idx = self.cmb_char.current()
        if idx < 0 or idx >= len(self.chars):
            return
        cid = self.chars[idx]['char_id']
        run_async(self, lambda: self.gdb.get_char_detail(cid), self._on_char_detail)

    def _on_char_detail(self, d):
        self.cur_char = d
        job = JOB_NAMES.get(d['job'], d['job'])
        gm = 'GM' if d['builder'] >= 1 else '普通'
        self.lbl_charinfo.configure(
            text=f"ID:{d['char_id']}  {job}  Lv.{d['lev']}  金币:{d['money']}  "
                 f"灵魂币:{d['soul_money']}  [{gm}]")
        self.txt_char.configure(state='normal')
        self.txt_char.delete('1.0', 'end')
        self.txt_char.insert('end',
            f"角色名: {d['name']}\n"
            f"角色DBID: {d['char_id']}\n"
            f"账号ID: {d['account_id']}\n"
            f"职业: {JOB_NAMES.get(d['job'], d['job'])} (job_type={d['job']})\n"
            f"等级: {d['lev']}    经验: {d['exp']}\n"
            f"金币: {d['money']}\n"
            f"游戏内灵魂币: {d['soul_money']}\n"
            f"GM(builder_lev): {d['builder']}")
        self.txt_char.configure(state='disabled')
        self.status(f'已选中角色: {d["name"]}')

    def refresh(self):
        if not self.require_sql():
            return
        # 记住当前选中, 重载账号列表后尽量还原
        prev_acct = None
        prev_char = None
        if 0 <= self.cmb_acct.current() < len(self.account_names):
            prev_acct = self.account_names[self.cmb_acct.current()]['name']
        if 0 <= self.cmb_char.current() < len(self.chars):
            prev_char = self.chars[self.cmb_char.current()]['name']
        self._pending_char = prev_char
        kw = self.ent_acctq.get().strip()
        if prev_acct and not kw:
            kw = prev_acct
        run_async(self, lambda: self.gdb.find_account(kw), self._on_refresh_accounts)

    def _on_refresh_accounts(self, rows):
        prev_acct = None
        if 0 <= self.cmb_acct.current() < len(self.account_names):
            prev_acct = self.account_names[self.cmb_acct.current()]['name']
        self.account_names = rows
        vals = [f"{r['name']}  (ID:{r['id']})" for r in rows]
        self.cmb_acct['values'] = vals
        pick = 0
        if prev_acct:
            for i, r in enumerate(rows):
                if r['name'] == prev_acct:
                    pick = i
                    break
        if vals:
            self.cmb_acct.current(pick)
            self._refresh_chars_only()
        else:
            self.cmb_acct.set('')
            self.cmb_char['values'] = []
            self.status('未找到账号')

    def _refresh_chars_only(self):
        idx = self.cmb_acct.current()
        if idx < 0 or idx >= len(self.account_names):
            return
        name = self.account_names[idx]['name']
        run_async(self, lambda: self.gdb.list_chars(name), self._on_refresh_chars)

    def _on_refresh_chars(self, rows):
        want = getattr(self, '_pending_char', None)
        self.chars = rows
        vals = [f"{r['name']}  (Lv.{r['lev']} {JOB_NAMES.get(r['job'], r['job'])})"
                for r in rows]
        self.cmb_char['values'] = vals
        pick = 0
        if want:
            for i, r in enumerate(rows):
                if r['name'] == want:
                    pick = i
                    break
        if vals:
            self.cmb_char.current(pick)
            self.on_char_pick()
        else:
            self.cmb_char.set('')
            self.cur_char = None
            self.status('该账号下无未删除角色')
        self._pending_char = None

    # ----------------------------------------------------------- 物品
    def load_items(self):
        path = ITEM_FILE
        if not os.path.exists(path):
            path = filedialog.askopenfilename(
                title='选择 ITEM.txt', filetypes=[('文本文件', '*.txt'), ('所有文件', '*.*')])
            if not path:
                return
        items, bad, enc = self._parse_item_file(path)
        self.items = items
        self.lbl_itemcnt.configure(text=f'{len(items)} 条')
        self.filter_items()
        self.status(f'已载入 {len(items)} 个物品 (编码 {enc}, 跳过 {bad} 行无效)')

    @staticmethod
    def _parse_item_file(path):
        """按候选编码读取 ITEM.txt, 返回 (items, bad, used_encoding)。
        以'是否出现替换字符/解码错误'判定编码, 兼容 UTF-8 与 GBK(老客户端导出)。"""
        with open(path, 'rb') as fp:
            raw = fp.read()
        last_items, last_bad, last_enc = [], 0, 'latin1'
        for enc in ('utf-8-sig', 'utf-8', 'gb18030', 'cp949'):
            try:
                text = raw.decode(enc)
            except UnicodeDecodeError:
                continue
            if '\ufffd' in text:
                continue
            items, bad = [], 0
            for line in text.splitlines():
                line = line.strip()
                if not line or ',' not in line:
                    continue
                sid, desc = line.split(',', 1)
                sid = sid.strip()
                if sid.isdigit():
                    items.append((int(sid), desc.strip()))
                else:
                    bad += 1
            if items:
                return items, bad, enc
            last_items, last_bad, last_enc = items, bad, enc
        return last_items, last_bad, last_enc

    def filter_items(self):
        kw = self.var_itemfilter.get().strip().lower()
        self.lst_items.delete(0, 'end')
        for iid, desc in self.items:
            text = f'{iid}  {desc}'
            if not kw or kw in text.lower():
                self.lst_items.insert('end', text)

    def on_item_pick(self):
        sel = self.lst_items.curselection()
        if not sel:
            return
        text = self.lst_items.get(sel[0])
        iid = text.split()[0]
        self.var_item_id.set(iid)
        self.var_selected_item.set('已选: ' + text)

    # ----------------------------------------------------------- 发入背包
    def do_send_bag(self):
        """直接把物品写入角色背包(bag_id=0)。"""
        if not self.require_char():
            return
        try:
            cid = self.cur_char['char_id']
            class_id = int(self.var_item_id.get().strip() or 0)
            qty = int(self.var_item_qty.get().strip() or 1)
        except ValueError:
            messagebox.showwarning('提示', '物品ID/数量必须是整数')
            return
        if class_id <= 0:
            messagebox.showwarning('提示', '请先选择/输入要发放的物品ID')
            return
        item_meta = self.gdata.item_meta(class_id)
        if item_meta is None:
            messagebox.showerror('物品ID 无效',
                                 f'物品ID {class_id} 不在服务端 ItemData 物品表中。\n'
                                 '请从“载入 ITEM.txt”列表里选择有效物品。')
            return
        try:
            ms = int(item_meta.get('maxstack') or 1)
        except ValueError:
            ms = 1
        kind = '装备' if str(item_meta.get('type', '')) in ('2', '3') else '物品'

        # 发送前先检测初始包+扩展包空闲槽
        def pre_check():
            return self.gdb.bag_free_slots(cid)

        def after_check(info):
            (init_bid, init_cap, init_free), extras, total_free = info
            extra_txt = ('' if not extras
                         else '\n扩展背包空闲: ' + ', '.join(
                             f'{bid}号{free}格' for bid, cap, free in extras))
            # 估算所需槽位上限(不考虑与现有堆叠合并时的保守值)
            need_slots = qty if ms <= 1 else (qty + ms - 1) // ms
            if total_free <= 0:
                messagebox.showerror(
                    '背包已满',
                    f'{self.cur_char["name"]} 的初始背包(30格)与全部扩展背包均已满。\n'
                    '请进游戏清理后再发。')
                return
            if need_slots > total_free:
                if not messagebox.askokcancel(
                        '空位可能不足',
                        f'{self.cur_char["name"]} 当前总空闲 {total_free} 格\n'
                        f'初始背包空闲: {init_free}/{init_cap}{extra_txt}\n'
                        f'本次最多可能需要 {need_slots} 格(若能并入现有堆叠则更少)。\n\n'
                        '仍要尝试发放吗?(放不下的部分会中止, 不会写到背包外)'):
                    return
            elif not messagebox.askyesno(
                    '确认发入背包',
                    f'给 {self.cur_char["name"]} 发入背包?\n'
                    f'{kind}ID={class_id} {item_meta.get("name","")}\n'
                    f'数量={qty}' + (f' (单组上限{ms}, 自动堆叠/分槽)' if ms > 1 else '') +
                    f'\n\n初始背包空闲: {init_free}/{init_cap}{extra_txt}'):
                return
            self._do_send_bag_commit(cid, class_id, qty, item_meta)

        run_async(self, pre_check, after_check)

    def _do_send_bag_commit(self, cid, class_id, qty, item_meta):
        name = self.cur_char['name']

        def task():
            return self.gdb.add_to_bag(cid, class_id, qty, item_meta)

        def ok(ids):
            messagebox.showinfo(
                '成功',
                f'已直接发入背包, 共 {len(ids)} 个槽位。\n'
                '若角色在线, 请小退到角色选择再进入刷新背包查看(切地图不刷新)。')
            self.status(f'已给 {name} 发入背包 {class_id} x{qty}')

        run_async(self, task, ok)

    # ----------------------------------------------------------- GM/货币
    def do_set_builder(self, level):
        if not self.require_char():
            return
        cid = self.cur_char['char_id']
        run_async(self, lambda: self.gdb.set_builder(cid, level),
                  lambda _: (messagebox.showinfo('成功', 'GM权限已更新'),
                             self.on_char_pick()))

    def do_add_money(self, sign):
        if not self.require_char():
            return
        try:
            amount = int(self.var_add_money.get().strip()) * sign
        except ValueError:
            messagebox.showwarning('提示', '金额必须是整数')
            return
        cid = self.cur_char['char_id']
        run_async(self, lambda: self.gdb.add_money(cid, amount),
                  lambda new: (messagebox.showinfo('成功', f'金币已调整, 当前 {new}'),
                               self.on_char_pick()))

    def do_add_soul(self, sign):
        if not self.require_char():
            return
        try:
            amount = int(self.var_add_soul.get().strip()) * sign
        except ValueError:
            messagebox.showwarning('提示', '数量必须是整数')
            return
        sync = self.var_soul_sync.get()
        web_user = self.var_soul_web_user.get().strip()
        if sync:
            if not (self.wdb and self.wdb.connected):
                messagebox.showwarning('提示', '勾选了同步网页 balance, 但 MySQL 未连接')
                return
            if not web_user:
                messagebox.showwarning('提示', '请填写要同步的网页账号名')
                return
        cid = self.cur_char['char_id']

        def task():
            self.gdb.add_soul_money(cid, amount)
            web_new = None
            if sync:
                web_new = self.wdb.adjust_balance(web_user, amount)
            return web_new

        def done(web_new):
            msg = '游戏内灵魂币已调整'
            if sync and web_new is not None:
                msg += f'\n网页账号 {web_user} balance 同步为 {web_new}'
            messagebox.showinfo('成功', msg)
            self.on_char_pick()

        run_async(self, task, done)

    # ----------------------------------------------------------- BUFF
    def do_add_buff(self):
        if not self.require_char():
            return
        try:
            bid = int(self.var_buff_id.get().strip())
            lv = int(self.var_buff_lv.get().strip() or 1)
            dur = int(self.var_buff_dur.get().strip() or 0)
        except ValueError:
            messagebox.showwarning('提示', 'Buff ID/等级/时长必须是整数')
            return
        cid = self.cur_char['char_id']
        run_async(self, lambda: self.gdb.add_buff(cid, bid, lv, dur),
                  lambda _: (messagebox.showinfo('成功', 'BUFF 已写入(重新登录或切换场景生效)'),
                             self.do_list_buff()))

    def do_del_buff(self):
        if not self.require_char():
            return
        try:
            bid = int(self.var_buff_id.get().strip())
        except ValueError:
            messagebox.showwarning('提示', '请输入要去除的 Buff ID')
            return
        cid = self.cur_char['char_id']
        run_async(self, lambda: self.gdb.remove_buff(cid, bid),
                  lambda _: (messagebox.showinfo('成功', 'BUFF 已去除'), self.do_list_buff()))

    def do_list_buff(self):
        if not self.require_char():
            return
        cid = self.cur_char['char_id']
        run_async(self, lambda: self.gdb.list_buffs(cid), self._on_buffs)

    def _on_buffs(self, rows):
        self.lst_buffs.delete(0, 'end')
        if not rows:
            self.lst_buffs.insert('end', '（无 BUFF）')
        for r in rows:
            nm = self.gdata.buff_name(r['buff_id'])
            self.lst_buffs.insert(
                'end', f"ID:{r['buff_id']}  Lv:{r['level']}  "
                       f"累积:{r['accumulation']}  剩余:{r['remain']}秒  {nm}")

    # ----------------------------------------------------------- 传送点
    def do_add_warp(self):
        if not self.require_char():
            return
        try:
            region = int(self.var_warp_region.get().strip())
        except ValueError:
            messagebox.showwarning('提示', '区域ID必须是整数')
            return
        cid = self.cur_char['char_id']
        run_async(self, lambda: self.gdb.register_warp(cid, region),
                  lambda _: (messagebox.showinfo('成功', '传送点已开放'), self.do_list_warp()))

    def do_list_warp(self):
        if not self.require_char():
            return
        cid = self.cur_char['char_id']
        run_async(self, lambda: self.gdb.list_warps(cid), self._on_warps)

    def _on_warps(self, rows):
        self.lst_warps.delete(0, 'end')
        if not rows:
            self.lst_warps.insert('end', '（无已开放传送点）')
        area = self._cur_area()
        for r in rows:
            hits = self.gdata.region_name(r, area=area)
            nm = hits[0][2] if hits else ''
            self.lst_warps.insert('end', f'区域ID: {r}  {nm}')
        # 角色 area 可能变了, 同步右侧字典过滤
        if hasattr(self, 'tree_region'):
            self.filter_region_dict()

    # ----------------------------------------------------------- 封停
    def do_add_restriction(self):
        if not self.require_char():
            return
        try:
            rtype = int(self.var_rest_type.get())
            dur = int(self.var_rest_dur.get().strip())
        except ValueError:
            messagebox.showwarning('提示', '类型/时长必须是整数')
            return
        cid = self.cur_char['char_id']
        aid = self.cur_char['account_id']
        if not messagebox.askyesno('确认', f'封停账号ID {aid} / 角色 {cid} ?'):
            return
        run_async(self,
                  lambda: self.gdb.add_restriction(aid, cid, rtype, dur),
                  lambda _: (messagebox.showinfo('成功', '封停记录已写入'), self.do_list_restriction()))

    def do_list_restriction(self):
        if not self.require_sql():
            return
        aid = self.cur_char['account_id'] if self.cur_char else None
        run_async(self, lambda: self.gdb.list_restrictions(account_id=aid), self._on_rest)

    def _on_rest(self, rows):
        for it in self.tree_rest.get_children():
            self.tree_rest.delete(it)
        for r in rows:
            self.tree_rest.insert('', 'end', iid=str(r['id']),
                                  values=(r['id'], r['account_id'], r['user_id'],
                                          r['type'], r['end_time']))

    def do_del_restriction(self):
        sel = self.tree_rest.selection()
        if not sel:
            messagebox.showinfo('提示', '请先选择一条记录')
            return
        rid = int(sel[0])
        run_async(self, lambda: self.gdb.del_restriction(rid),
                  lambda _: (messagebox.showinfo('成功', '已解除封停'), self.do_list_restriction()))

    # ----------------------------------------------------------- 网页账号
    def web_query(self):
        if not self.require_mysql():
            return
        u = self.var_web_user.get().strip()
        if not u:
            messagebox.showinfo('提示', '请输入网页账号')
            return
        run_async(self, lambda: self.wdb.get_user(u), self._on_web_user)

    def _on_web_user(self, u):
        if not u:
            self.lbl_web_info.configure(text='账号不存在', foreground='red')
            return
        self.lbl_web_info.configure(
            text=f"id={u['id']}  账号={u['username']}  灵魂币balance={u['balance']}  注册={u['join_date']}",
            foreground='#0050a0')
        self.var_web_bal.set(str(u['balance']))

    def web_list_all(self):
        if not self.require_mysql():
            return
        run_async(self, lambda: self.wdb.search_users(''), self._on_web_list)

    def _on_web_list(self, rows):
        self.tree_web.delete(*self.tree_web.get_children())
        for u in rows:
            self.tree_web.insert('', 'end', iid=str(u['id']),
                                 values=(u['id'], u['username'], u['balance'], ''))
        self.status(f'网页账号 {len(rows)} 个, 双击行可填充到输入框')

    def _on_web_row_pick(self):
        sel = self.tree_web.selection()
        if not sel:
            return
        v = self.tree_web.item(sel[0], 'values')
        self.var_web_user.set(v[1])
        self.var_web_bal.set(v[2])
        self.lbl_web_info.configure(
            text=f'id={v[0]}  账号={v[1]}  灵魂币balance={v[2]}', foreground='#0050a0')

    def web_adjust(self, sign):
        if not self.require_mysql():
            return
        u = self.var_web_user.get().strip()
        try:
            delta = int(self.var_web_delta.get().strip()) * sign
        except ValueError:
            messagebox.showwarning('提示', '增减量必须是整数')
            return

        def task():
            cur = self.wdb.adjust_balance(u, delta)
            return cur
        run_async(self, task,
                  lambda cur: (messagebox.showinfo('成功', f'balance 已{'增加' if sign>0 else '扣减'}, 当前 {cur}'),
                               self.web_query()))

    def web_register(self):
        if not self.require_mysql():
            return
        u = self.var_web_user.get().strip()
        p = self.var_web_pwd.get()
        if not u or not p:
            messagebox.showinfo('提示', '请输入账号和密码')
            return
        try:
            bal0 = int(self.var_web_bal0.get().strip() or 0)
        except ValueError:
            messagebox.showwarning('提示', '初始灵魂币必须是整数')
            return
        try:
            days = int(self.var_web_days.get().strip() or 365)
            if days <= 0:
                raise ValueError
        except ValueError:
            messagebox.showwarning('提示', '有效时间必须是正整数(天), 默认365')
            return
        run_async(self, lambda: self.wdb.register(u, p, bal0, days),
                  lambda nu: (messagebox.showinfo('成功',
                                                  f'注册成功: {nu["username"]}\n有效期 {days} 天'),
                              self.web_query()))

    def web_reset_pwd(self):
        if not self.require_mysql():
            return
        u = self.var_web_user.get().strip()
        p = self.var_web_pwd.get()
        if not u or not p:
            messagebox.showinfo('提示', '请输入账号和新密码')
            return
        run_async(self, lambda: self.wdb.set_password(u, p),
                  lambda _: (messagebox.showinfo('成功', '密码已重置(哈希与网页一致)'),))

    def web_set_balance(self):
        if not self.require_mysql():
            return
        u = self.var_web_user.get().strip()
        try:
            v = int(self.var_web_bal.get().strip())
        except ValueError:
            messagebox.showwarning('提示', '余额必须是整数')
            return
        run_async(self, lambda: self.wdb.set_balance(u, v),
                  lambda _: (messagebox.showinfo('成功', f'balance 已设为 {v}'), self.web_query()))

    def web_token(self):
        if not self.require_mysql():
            return
        u = self.var_web_user.get().strip()
        run_async(self, lambda: self.wdb.issue_token(u), self._on_token)

    def _on_token(self, res):
        token, is_new = res
        self.var_web_token.set(token)
        self.status('已签发新 token' if is_new else '复用当前有效 token')

    # ----------------------------------------------------------- GM 命令
    def filter_cmds(self):
        cat = self.var_cmd_cat.get()
        q = self.var_cmd_q.get().strip().lower()
        for it in self.tree_cmd.get_children():
            self.tree_cmd.delete(it)
        for cat0, cmd, arg, desc in self._all_cmd_rows:
            if cat != '全部' and cat0 != cat:
                continue
            hay = f'{cmd} {arg} {desc}'.lower()
            if q and q not in hay:
                continue
            self.tree_cmd.insert('', 'end', values=(cat0, cmd, arg, desc))

    def copy_cmd(self):
        sel = self.tree_cmd.selection()
        if not sel:
            messagebox.showinfo('提示', '请先选择一条命令')
            return
        v = self.tree_cmd.item(sel[0], 'values')
        self._copy(f'{v[1]} {v[2]}'.strip())

    def _copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status(f'已复制: {text}')


def main():
    App().mainloop()


if __name__ == '__main__':
    main()
