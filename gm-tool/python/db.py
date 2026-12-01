# -*- coding: utf-8 -*-
# by:damiao
"""
EOS 70级 GM 工具 - 数据库访问层  (by:damiao)
SQL Server: GameDB / SessionDB  (pymssql, TDS 7.0)
MySQL      : admin_eos_api       (pymysql) 网页账号/灵魂币balance/token

所有写操作均调用 70 级数据库里已核实的官方存储过程，不自行拼写业务表，
仅在网页账号区直接操作 MySQL(网页后端本身也是直接改这些表)。
"""
import threading
from functools import wraps

import pymssql
import pymysql

from corebridge import (web_hash_password, gen_token,
                        sql_password as _sql_pwd,
                        mysql_password as _mysql_pwd)


def _locked(fn):
    """串行化同一数据库实例上的调用, 避免多个后台线程共用一个连接
    触发 TDS 20019(results pending)/pymysql 并发错误。"""
    @wraps(fn)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return fn(self, *args, **kwargs)
    return wrapper

# 网页账号口令摘要 / token / 数据库口令均由原生核心 corebridge 提供，
# 本模块不落任何盐、字母表或明文口令。

# 职业映射(依据服务端 DefaultCharacterData.json 的官方标识:
#  1=Rogue刺客 2=Guardian守护者 3=Sorceress魔法师 4=Warrior战士
#  5=Archer神射手 6=Warlock术士)
JOB_NAMES = {
    0: '无',
    1: '刺客',
    2: '守护者',
    3: '魔法师',
    4: '战士',
    5: '神射手',
    6: '术士',
}


class DbError(Exception):
    pass


class GameDatabase:
    """连接 70 级 SQL Server, 操作 GameDB / SessionDB。"""

    def __init__(self, host='127.0.0.1', port=1433, user='sa',
                 password=None, timeout=15):
        if password is None:
            password = _sql_pwd()
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.timeout = timeout
        self._conn = None
        self._lock = threading.RLock()

    # ---------------- 连接管理 ----------------
    @_locked
    def connect(self):
        try:
            self._conn = pymssql.connect(
                server=self.host, port=self.port, user=self.user,
                password=self.password, tds_version='7.0',
                login_timeout=8, timeout=self.timeout, autocommit=True,
                charset='UTF-8')
        except Exception as e:
            raise DbError(f'SQL Server 连接失败: {e}')
        cur = self._conn.cursor()
        cur.execute('USE GameDB')

    @property
    def connected(self):
        return self._conn is not None

    @_locked
    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
        self._conn = None

    def _cur(self):
        if self._conn is None:
            raise DbError('SQL Server 未连接')
        return self._conn.cursor()

    # ---------------- 账号 / 角色 ----------------
    @_locked
    def find_account(self, account_name):
        """按账号名精确/模糊查 GameDB.SB_ACCOUNT, 返回账号列表。
        account_name 为空时返回最近创建的账号列表(供刷新/初始化)。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        kw = (account_name or '').strip()
        if not kw:
            cur.execute(
                "SELECT TOP 200 ID, name FROM dbo.SB_ACCOUNT WITH(READUNCOMMITTED) "
                "ORDER BY ID DESC")
        else:
            cur.execute(
                "SELECT ID, name FROM dbo.SB_ACCOUNT WITH(READUNCOMMITTED) "
                "WHERE name LIKE %s ORDER BY ID", ('%' + kw + '%',))
        return [{'id': int(r[0]), 'name': r[1]} for r in cur.fetchall()]

    @_locked
    def list_chars(self, account_name):
        """调用官方 EWM_FindCharByAccountName, 返回该账号下未删除角色。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute(
            "EXEC dbo.EWM_FindCharByAccountName @AccountName=%s, @final_deleted=%s",
            (str(account_name), 'N'))
        rows = []
        for r in cur.fetchall():
            rows.append({
                'account_name': r[0],
                'account_id': int(r[1]) if r[1] is not None else None,
                'char_id': int(r[2]),
                'job': int(r[4]) if r[4] is not None else 0,
                'name': r[5],
                'lev': int(r[8]) if r[8] is not None else 0,
                'exp': int(r[9]) if r[9] is not None else 0,
                'money': int(r[10]) if r[10] is not None else 0,
                'area_id': int(r[13]) if r[13] is not None else 0,
                'region_id': int(r[14]) if r[14] is not None else 0,
            })
        return rows

    @_locked
    def get_char_detail(self, char_id):
        """角色详细信息: 等级/金币/GM标志/游戏内灵魂币。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute(
            "SELECT U.ID, U.account_id, U.name, U.job_type, "
            "ISNULL(I.lev,0), ISNULL(I.exp,0), ISNULL(I.money,0), "
            "ISNULL(I.builder_lev,0), ISNULL(SM.soul_money,0), "
            "ISNULL(P.area_id,0), ISNULL(P.region_id,0) "
            "FROM dbo.SB_USER U WITH(READUNCOMMITTED) "
            "LEFT JOIN dbo.SB_USER_INFO I ON U.ID=I.ID "
            "LEFT JOIN dbo.SB_USER_SOUL_MONEY SM ON SM.user_db_id=U.ID "
            "LEFT JOIN dbo.SB_USER_POS P ON P.ID=U.ID "
            "WHERE U.ID=%s", (char_id,))
        r = cur.fetchone()
        if not r:
            raise DbError(f'角色不存在: {char_id}')
        return {
            'char_id': int(r[0]),
            'account_id': int(r[1]) if r[1] is not None else None,
            'name': r[2],
            'job': int(r[3]) if r[3] is not None else 0,
            'lev': int(r[4]),
            'exp': int(r[5]),
            'money': int(r[6]),
            'builder': int(r[7]),
            'soul_money': int(r[8]),
            'area_id': int(r[9]),
            'region_id': int(r[10]),
        }

    # 邮件发送者类型(依据客户端 GFx4_Mail.swf 内枚举):
    #   0=NONE 1=NO_MESSAGE 2=NORMAL_MAIL 3=MOBILE_MAIL
    #   4=SYSTEM_MAIL 5=MSYSTEM_MAIL 6=GM_MAIL
    SENDER_NORMAL = 2
    SENDER_MOBILE = 3
    SENDER_SYSTEM = 4
    SENDER_MSYSTEM = 5
    SENDER_GM = 6

    # 官方存储过程 SB_SendPost/ewm_AddMultipleItemToUser 的入参宽度(网络封包按此,
    # 即使表列更宽也不要超过, 否则客户端解析异常会直接断线)。
    LIMIT_SENDER = 64
    LIMIT_TITLE = 50
    LIMIT_TEXT = 500

    # ---------------- 发物品 / 金币(邮件) ----------------
    @_locked
    def send_item(self, char_id, class_id=0, quantity=1, money=0,
                  title='GM', text='', sender_name='EOS_GM', sender_type=None,
                  item_meta=None):
        """直接调用官方存储过程发邮件, 不自建任何过程, 也不再手插三张表:
          - 带物品: EXEC ewm_AddMultipleItemToUser(TVP NewItemList/RandomOptionList),
            由官方逻辑按物品类型创建 SB_ITEM(bag_id=-4) 及 EQUIPMENT/POSSESSION 等
            子表、写 SB_POST_BOX / SB_POST_ATTACHED_ITEM, attached_item_type=2。
          - 纯金币: 直接 INSERT SB_POST_BOX(attached_item_type=0, attached_money=钱)。
        item_meta: 可选 dict(class_id 对应 items.csv 一行)。装备(Type2/3)会用其最大
          耐久 durmax 并由官方过程建 EQUIPMENT 行; 非装备按官方新物品传
          durability=-1/identified=2/possessed=2(不建子表)。
        sender_type 默认 SYSTEM_MAIL(4): 玩家邮件(1/2)按 sender_dbid 关联真实发件人,
          GM 伪造(sender_dbid=0)的玩家邮件客户端打开时解析发件人数据异常会断线。
        字段按官方入参宽度截断(sender 64/title 50/text 500)。
        返回 (post_id, item_dbid_or_None)。
        """
        class_id = int(class_id)
        quantity = int(quantity)
        money = int(money)
        char_id = int(char_id)
        sender_type = int(self.SENDER_SYSTEM if sender_type is None else sender_type)
        sender_name = (str(sender_name) or '')[:self.LIMIT_SENDER]
        title = (str(title) or '')[:self.LIMIT_TITLE]
        text = (str(text) or '')[:self.LIMIT_TEXT]

        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("SELECT name FROM dbo.SB_USER WITH(READUNCOMMITTED) WHERE ID=%s",
                    (char_id,))
        row = cur.fetchone()
        if not row:
            raise DbError(f'角色不存在: {char_id}')
        recv_name = row[0]

        has_item = class_id > 0 and quantity > 0

        # 装备(Type 2/3)需要真正的最大耐久并建 EQUIPMENT 行; 其余按官方新物品默认。
        is_equipment = bool(item_meta) and str(item_meta.get('type', '')) in ('2', '3')
        if is_equipment:
            try:
                durability = int(item_meta.get('durmax') or 0)
            except (TypeError, ValueError):
                durability = 0
            if durability <= 0:
                durability = 1
            identified = 0          # estimated=0 未鉴定, 官方装备如此
        else:
            durability = -1
            identified = 2
        expiration_date = -1
        possessed = 2
        seal_count = 0
        grade = -1
        experience = 0

        # 单封最多 5 个附件(官方每 5 件一封); 这里只发一件, 数量走 NewItemList。
        def esc(v):
            return str(v).replace("'", "''")

        if has_item:
            # 在 T-SQL 内构造表值参数, 避免依赖驱动层 TVP 支持。
            sql = (
                "SET NOCOUNT ON; "
                "DECLARE @il dbo.NewItemList; "
                "DECLARE @rol dbo.RandomOptionList; "
                "INSERT INTO @il (row_id,class_id,quantity,durability,expiration_date,"
                "seal_count,possessed,identified,grade,experience) "
                "VALUES (1,%d,%d,%d,%d,%d,%d,%d,%d,%f); "
                "EXEC dbo.ewm_AddMultipleItemToUser "
                "@sender_type=%d,@sender_dbid=0,@sender_name='%s',"
                "@recipient_dbid=%d,@recipient_name='%s',@max_receive_count=9999,"
                "@title='%s',@text='%s',@attached_money=%d,"
                "@attached_item_type=2,@item_list=@il,@random_option_list=@rol;"
            ) % (class_id, quantity, durability, expiration_date, seal_count,
                 possessed, identified, grade, experience,
                 sender_type, esc(sender_name), char_id, esc(recv_name),
                 esc(title), esc(text), money)
            cur.execute(sql)
            # 官方过程最后 SELECT UserPostTable: user_id, post_id, attached_item_count, money
            res = cur.fetchall()
            post_id = int(res[0][1]) if res and res[0][1] is not None else 0
            item_dbid = None
            if post_id:
                cur.execute(
                    "SELECT TOP 1 item_key FROM dbo.SB_POST_ATTACHED_ITEM WITH(NOLOCK) "
                    "WHERE post_id=%d ORDER BY item_key DESC", (post_id,))
                r2 = cur.fetchone()
                if r2:
                    item_dbid = int(r2[0])
            return (post_id, item_dbid)

        # 纯金币邮件: 官方 SB_SendPost 的无附件分支等价 INSERT。
        cur.execute(
            "INSERT INTO dbo.SB_POST_BOX (sender_type,sender_dbid,sender_name,"
            "recipient_dbid,recipient_name,title,text,attached_money,attached_item_type) "
            "VALUES (%s,0,%s,%s,%s,%s,%s,%s,0); "
            "SELECT CAST(SCOPE_IDENTITY() AS INT)",
            (sender_type, sender_name, char_id, recv_name, title, text, money))
        post_id = int(cur.fetchone()[0])
        return (post_id, None)

    # ---------------- 直接发入背包 ----------------
    # 背包容量模型(由线上 SB_ITEM_BAG / 全服槽位统计确认):
    #   bag_id=0                 初始背包, 固定 30 格(slot 0..29), 不随等级变化
    #   SB_ITEM_BAG(bag_type=0)  普通扩展背包(道具1001/1003), 每个 max_slot_count 格,
    #                            slot_index 1..4, 最多4个; 其 ID 即 SB_ITEM.bag_id
    #   SB_ITEM_BAG(bag_type=3)  宠物背包, 不能放普通物品, 不纳入发放
    BAG_INIT_ID = 0
    BAG_INIT_SLOTS = 30

    def _usable_bags(self, cur, char_id):
        """返回可放普通物品的包列表, 按 (bag_id, 容量, {已占用slot}) 升序:
        初始包(0)优先, 然后已拥有的普通扩展包(bag_type=0)。"""
        bags = [(self.BAG_INIT_ID, self.BAG_INIT_SLOTS)]
        cur.execute(
            "SELECT ID,max_slot_count FROM dbo.SB_ITEM_BAG WITH(UPDLOCK) "
            "WHERE owner_dbid=%s AND bag_type=0 ORDER BY slot_index",
            (char_id,))
        for bid, cap in cur.fetchall():
            cap = int(cap)
            if cap > 0:
                bags.append((int(bid), cap))
        result = []
        for bid, cap in bags:
            cur.execute(
                "SELECT slot_index FROM dbo.SB_ITEM WITH(UPDLOCK) "
                "WHERE owner_id=%s AND bag_id=%s AND is_deleted=0",
                (char_id, bid))
            used = {int(r[0]) for r in cur.fetchall()}
            result.append((bid, cap, used))
        return result

    @_locked
    def bag_free_slots(self, char_id):
        """只读: 返回 (初始空闲, 扩展空闲list[(bag_id,cap,used)], 总空闲)。供发送前提示。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("SELECT 1 FROM dbo.SB_USER WITH(READUNCOMMITTED) WHERE ID=%s", (char_id,))
        if not cur.fetchone():
            raise DbError(f'角色不存在: {char_id}')
        bags = self._usable_bags(cur, char_id)
        detail = [(bid, cap, sum(1 for s in range(cap) if s not in used))
                  for bid, cap, used in bags]
        total_free = sum(f for _, _, f in detail)
        return detail[0], detail[1:], total_free

    @_locked
    def add_to_bag(self, char_id, class_id, quantity=1, item_meta=None):
        """直接把物品写入角色背包(初始30格 + 已拥有的普通扩展包), 不走邮件。
        - 可堆叠物: 跨所有包优先合入同类未满槽(<=MaxStack), 余量再分到空槽;
        - 装备(Type2/3): MaxStack=1, 每件一槽, 并按最大耐久写 SB_ITEM_EQUIPMENT;
        - 初始包优先, 扩展包次之; 全部包满才报“空间不足”。
        返回新增物品的 [item_dbid, ...] 列表。整段事务, 失败回滚。
        """
        class_id = int(class_id)
        quantity = int(quantity)
        char_id = int(char_id)
        if class_id <= 0 or quantity <= 0:
            raise DbError('物品ID 和数量必须为正数')

        try:
            max_stack = int((item_meta or {}).get('maxstack') or 1)
        except (TypeError, ValueError):
            max_stack = 1
        if max_stack <= 0:
            max_stack = 1
        is_equipment = bool(item_meta) and str(item_meta.get('type', '')) in ('2', '3')
        if is_equipment:
            max_stack = 1
            try:
                durability = int(item_meta.get('durmax') or 0)
            except (TypeError, ValueError):
                durability = 0
            if durability <= 0:
                durability = 1

        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("SELECT name FROM dbo.SB_USER WITH(READUNCOMMITTED) WHERE ID=%s",
                    (char_id,))
        if not cur.fetchone():
            raise DbError(f'角色不存在: {char_id}')

        cur.execute("BEGIN TRAN")
        created = []
        try:
            bags = self._usable_bags(cur, char_id)
            remain = quantity

            # 1) 可堆叠物: 跨包先合入同类、未满槽(初始包优先)
            if max_stack > 1:
                for bid, cap, used in bags:
                    if remain <= 0:
                        break
                    cur.execute(
                        "SELECT ID,amount FROM dbo.SB_ITEM WITH(UPDLOCK) "
                        "WHERE owner_id=%s AND bag_id=%s AND class_id=%s AND is_deleted=0 "
                        "ORDER BY slot_index",
                        (char_id, bid, class_id))
                    for item_dbid, amt in cur.fetchall():
                        if remain <= 0:
                            break
                        space = max_stack - int(amt)
                        if space <= 0:
                            continue
                        add = min(space, remain)
                        cur.execute("UPDATE dbo.SB_ITEM SET amount=amount+%s WHERE ID=%s",
                                    (add, item_dbid))
                        remain -= add

            # 2) 仍有剩余 -> 跨包找空槽(0..cap-1), 初始包优先
            for bid, cap, used in bags:
                if remain <= 0:
                    break
                for slot in range(cap):
                    if remain <= 0:
                        break
                    if slot in used:
                        continue
                    put = min(max_stack, remain)
                    cur.execute(
                        "INSERT INTO dbo.SB_ITEM (owner_id,bag_id,class_id,amount,slot_index) "
                        "VALUES (%s,%s,%s,%s,%s); SELECT CAST(SCOPE_IDENTITY() AS BIGINT)",
                        (char_id, bid, class_id, put, slot))
                    item_dbid = int(cur.fetchone()[0])
                    created.append(item_dbid)
                    used.add(slot)
                    if is_equipment:
                        # 背包里的真装备同样有 EQUIPMENT 行(estimated=0 未鉴定)。
                        cur.execute(
                            "INSERT INTO dbo.SB_ITEM_EQUIPMENT (ID,durability,estimated,reestimated) "
                            "VALUES (%s,%s,0,NULL)",
                            (item_dbid, durability))
                    remain -= put

            if remain > 0:
                raise DbError(
                    f'背包空间不足: 初始背包+{len(bags)-1}个扩展包均已满。'
                    '请先清理背包腾出空位再发。')

            cur.execute("COMMIT TRAN")
            return created
        except Exception:
            try:
                cur.execute("ROLLBACK TRAN")
            except Exception:
                pass
            raise

    # ---------------- 邮件列表 / 删除(清理错误邮件) ----------------
    @_locked
    def list_posts(self, char_id, limit=300):
        """读取角色邮件(含已软删), 供加载/清理错误邮件用。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute(
            "SELECT ID,sender_type,sender_name,title,attached_money,"
            "attached_item_type,send_time,"
            "CASE WHEN delete_time IS NULL THEN 0 ELSE 1 END "
            "FROM dbo.SB_POST_BOX WITH(READUNCOMMITTED) "
            "WHERE recipient_dbid=%s ORDER BY ID DESC",
            (int(char_id),))
        out = []
        for r in cur.fetchall():
            out.append({
                'post_id': int(r[0]),
                'sender_type': int(r[1]),
                'sender_name': r[2],
                'title': r[3],
                'money': int(r[4] or 0),
                'item_type': int(r[5] or 0),
                'send_time': r[6],
                'deleted': int(r[7]),
            })
        return out[:limit]

    @_locked
    def delete_post(self, char_id, post_id):
        """硬删除单封邮件, 连带删除附件和邮件区(bag_id=-4) SB_ITEM,
        让发错/打不开的邮件立即从邮箱消失。返回清理的附件物品数。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("BEGIN TRAN")
        try:
            cur.execute(
                "SELECT ID FROM dbo.SB_POST_BOX WHERE ID=%s AND recipient_dbid=%s",
                (int(post_id), int(char_id)))
            if not cur.fetchone():
                raise DbError(f'邮件不存在或不属于该角色: {post_id}')

            cur.execute(
                "SELECT item_key FROM dbo.SB_POST_ATTACHED_ITEM WHERE post_id=%s",
                (int(post_id),))
            item_keys = [int(x[0]) for x in cur.fetchall()]

            cur.execute("DELETE FROM dbo.SB_POST_ATTACHED_ITEM WHERE post_id=%s",
                        (int(post_id),))
            for ikey in item_keys:
                for tbl, col in (('SB_ITEM_RANDOM_ABILITY', 'ID'),
                                 ('SB_ITEM_REINFORCEMENT', 'ID'),
                                 ('SB_ITEM_EQUIPMENT', 'ID'),
                                 ('SB_ITEM_DURATION', 'item_dbid'),
                                 ('SB_ITEM_POSSESSION', 'item_dbid')):
                    cur.execute(f"DELETE FROM dbo.{tbl} WHERE {col}=%s", (ikey,))
                cur.execute("DELETE FROM dbo.SB_ITEM WHERE ID=%s AND bag_id=-4",
                            (ikey,))
            cur.execute("DELETE FROM dbo.SB_POST_BOX WHERE ID=%s", (int(post_id),))
            cur.execute("COMMIT TRAN")
            return len(item_keys)
        except Exception:
            try:
                cur.execute("ROLLBACK TRAN")
            except Exception:
                pass
            raise

    # ---------------- GM 权限 ----------------
    @_locked
    def set_builder(self, char_id, level):
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("EXEC dbo.SB_SetBuilder @id=%s,@level=%s",
                    (int(char_id), int(level)))

    # ---------------- BUFF ----------------
    @_locked
    def add_buff(self, char_id, buff_id, buff_level=1, duration=0,
                 accumulation=0):
        """duration=秒, 0 表示永久/无时限; start_time 用 0(登录/读取时由服务端处理)。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute(
            "EXEC dbo.SB_BuffInfected @user_id=%s,@buff_id=%s,"
            "@buff_level=%s,@accumulation=%s,@start_time=%s,@duration=%s",
            (int(char_id), int(buff_id), int(buff_level),
             int(accumulation), 0, int(duration)))

    @_locked
    def remove_buff(self, char_id, buff_id):
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("EXEC dbo.SB_BuffDisinfectedByID @user_id=%s,@buff_id=%s",
                    (int(char_id), int(buff_id)))

    @_locked
    def list_buffs(self, char_id):
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute(
            "SELECT buff_id,buff_level,accumulation,remain_time "
            "FROM dbo.SB_USER_BUFF WITH(READUNCOMMITTED) WHERE user_id=%s "
            "ORDER BY buff_id", (int(char_id),))
        return [{'buff_id': int(r[0]), 'level': int(r[1]),
                 'accumulation': int(r[2]), 'remain': int(r[3])}
                for r in cur.fetchall()]

    # ---------------- 传送点 ----------------
    @_locked
    def register_warp(self, char_id, region):
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("EXEC dbo.sb_RegisterWarpRegion @user_id=%s,@region=%s",
                    (int(char_id), int(region)))

    @_locked
    def list_warps(self, char_id):
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("EXEC dbo.sb_LoadWarpRegionList @user_id=%s",
                    (int(char_id),))
        return [int(r[0]) for r in cur.fetchall()]

    # ---------------- 金币 / 游戏内灵魂币 ----------------
    @_locked
    def add_money(self, char_id, amount):
        """增量, 可为负。官方过程 OUTPUT inserted.money。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("EXEC dbo.sb_UpdateMoney @owner_id=%s,@money=%s",
                    (int(char_id), int(amount)))
        r = cur.fetchone()
        return int(r[0]) if r and r[0] is not None else None

    @_locked
    def add_soul_money(self, char_id, point):
        """游戏内灵魂币(角色维度), 增量, 可为负。"""
        cur = self._cur()
        cur.execute("USE GameDB")
        cur.execute("EXEC dbo.EWM_UpdateSoulMoney @owner_id=%s,@point=%s",
                    (int(char_id), int(point)))

    # ---------------- 封停 / 解封(SessionDB) ----------------
    @_locked
    def add_restriction(self, account_id, char_id, restriction_type, duration):
        """duration=秒。返回 (user_id, restriction_id, type, end_timet32)。"""
        cur = self._cur()
        cur.execute("USE SessionDB")
        cur.execute(
            "EXEC dbo.sb_AddRestriction @account_id=%s,@user_id=%s,"
            "@restriction_type=%s,@duration=%s",
            (int(account_id), int(char_id), int(restriction_type),
             int(duration)))
        return cur.fetchall()

    @_locked
    def list_restrictions(self, account_id=None, char_id=None):
        cur = self._cur()
        cur.execute("USE SessionDB")
        sql = ("SELECT ID,account_id,user_id,restriction_type,end_time "
               "FROM dbo.SB_RESTRICTION WITH(READUNCOMMITTED) WHERE 1=1")
        params = []
        if account_id is not None:
            sql += " AND account_id=%s"
            params.append(int(account_id))
        if char_id is not None:
            sql += " AND user_id=%s"
            params.append(int(char_id))
        sql += " ORDER BY ID DESC"
        cur.execute(sql, tuple(params))
        return [{'id': int(r[0]), 'account_id': int(r[1]),
                 'user_id': int(r[2]), 'type': int(r[3]), 'end_time': r[4]}
                for r in cur.fetchall()]

    @_locked
    def del_restriction(self, restriction_id):
        cur = self._cur()
        cur.execute("USE SessionDB")
        cur.execute("EXEC dbo.sb_DeleteRestriction @restriction_id=%s",
                    (int(restriction_id),))
        return cur.fetchall()


class WebDatabase:
    """连接 MySQL admin_eos_api (网页账号 / balance 灵魂币 / token)。"""

    def __init__(self, host='127.0.0.1', port=3306, user='root',
                 password=None, db='admin_eos_api', timeout=10):
        if password is None:
            password = _mysql_pwd()
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.db = db
        self.timeout = timeout
        self._conn = None
        self._lock = threading.RLock()

    @_locked
    def connect(self):
        try:
            self._conn = pymysql.connect(
                host=self.host, port=self.port, user=self.user,
                password=self.password, database=self.db, charset='utf8mb4',
                connect_timeout=8, read_timeout=self.timeout,
                write_timeout=self.timeout, autocommit=True)
        except Exception as e:
            raise DbError(f'MySQL 连接失败: {e}')

    @property
    def connected(self):
        return self._conn is not None

    @_locked
    def close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
        self._conn = None

    def _cur(self):
        if self._conn is None:
            raise DbError('MySQL 未连接')
        # 服务端 wait_timeout=120, 空闲久了会被断开; 查询前 ping 自动重连,
        # 避免 pymysql 抛出空错误元组 (0, '')。
        try:
            self._conn.ping(reconnect=True)
        except Exception as e:
            raise DbError(f'MySQL 连接已失效, 请重新连接: {e}')
        return self._conn.cursor()

    # ---------------- 账号 ----------------
    @_locked
    def get_user(self, username):
        cur = self._cur()
        cur.execute(
            "SELECT id,username,balance,join_date,last_login "
            "FROM users WHERE username=%s", (username,))
        r = cur.fetchone()
        if not r:
            return None
        return {'id': r[0], 'username': r[1], 'balance': int(r[2]),
                'join_date': r[3], 'last_login': r[4]}

    @_locked
    def search_users(self, keyword):
        cur = self._cur()
        cur.execute(
            "SELECT id,username,balance FROM users "
            "WHERE username LIKE %s ORDER BY id DESC LIMIT 200",
            ('%' + keyword + '%',))
        return [{'id': r[0], 'username': r[1], 'balance': int(r[2])}
                for r in cur.fetchall()]

    @_locked
    def register(self, username, password, balance=0, valid_days=365):
        """注册网页账号: INSERT users(username,password,balance), 并按需求在 tokens
        表插入一条长效 token 表示账号有效期。
        tokens.date 在线上是“签发时间戳”, 全站用 `date > NOW()-INTERVAL 20 MINUTE`
        判活; 这里把 date 显式写成 NOW()+valid_days, 使该 token(及账号登录态)在
        valid_days 天内始终有效, gstart.php 的“近20分钟复用”逻辑会直接复用它。"""
        cur = self._cur()
        try:
            valid_days = int(valid_days)
        except (TypeError, ValueError):
            valid_days = 365
        if valid_days <= 0:
            valid_days = 365
        try:
            cur.execute(
                "INSERT INTO users (username,password,balance) "
                "VALUES (%s,%s,%s)",
                (username, web_hash_password(password), int(balance)))
            # 长效 token: date=未来 N 天(账号有效期)
            token = gen_token(64)
            cur.execute(
                "INSERT INTO tokens (token,username,date) "
                "VALUES (%s,%s,DATE_ADD(NOW(), INTERVAL %s DAY))",
                (token, username, valid_days))
        except pymysql.err.IntegrityError:
            raise DbError(f'账号已存在: {username}')
        return self.get_user(username)

    @_locked
    def set_password(self, username, new_password):
        cur = self._cur()
        cur.execute("UPDATE users SET password=%s WHERE username=%s",
                    (web_hash_password(new_password), username))
        if cur.rowcount == 0:
            raise DbError(f'账号不存在: {username}')

    # ---------------- 灵魂币 balance ----------------
    @_locked
    def get_balance(self, username):
        u = self.get_user(username)
        return None if u is None else u['balance']

    @_locked
    def set_balance(self, username, value):
        cur = self._cur()
        cur.execute("UPDATE users SET balance=%s WHERE username=%s",
                    (int(value), username))
        if cur.rowcount == 0:
            raise DbError(f'账号不存在: {username}')

    @_locked
    def adjust_balance(self, username, delta):
        """增减 balance(可负), 返回新余额; 不允许扣成负数。"""
        cur = self._cur()
        cur.execute("UPDATE users SET balance=balance+%s WHERE username=%s",
                    (int(delta), username))
        if cur.rowcount == 0:
            raise DbError(f'账号不存在: {username}')
        cur.execute("SELECT balance FROM users WHERE username=%s", (username,))
        new = int(cur.fetchone()[0])
        if new < 0:
            # 回滚到原值
            cur.execute("UPDATE users SET balance=balance-%s WHERE username=%s",
                        (int(delta), username))
            raise DbError('扣减后余额不能为负, 操作已撤销')
        return new

    # ---------------- token ----------------
    @_locked
    def list_tokens(self, username):
        cur = self._cur()
        cur.execute(
            "SELECT id,token,username,date FROM tokens "
            "WHERE username=%s ORDER BY id DESC LIMIT 20", (username,))
        return [{'id': r[0], 'token': r[1], 'username': r[2], 'date': r[3]}
                for r in cur.fetchall()]

    @_locked
    def issue_token(self, username):
        """与 gstart.php 等价: 20分钟内已有则复用, 否则生成 64 位新 token。"""
        if self.get_user(username) is None:
            raise DbError(f'账号不存在: {username}')
        cur = self._cur()
        cur.execute(
            "SELECT token FROM tokens WHERE username=%s "
            "AND date > NOW() - INTERVAL 20 MINUTE ORDER BY id DESC LIMIT 1",
            (username,))
        r = cur.fetchone()
        if r:
            return r[0], False
        token = gen_token(64)
        cur.execute("INSERT INTO tokens (token,username) VALUES (%s,%s)",
                    (token, username))
        return token, True

    @_locked
    def revoke_token(self, token):
        cur = self._cur()
        cur.execute("DELETE FROM tokens WHERE token=%s", (token,))
        return cur.rowcount
