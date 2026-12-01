# -*- coding: utf-8 -*-
# by:damiao
"""游戏静态数据: Buff / 区域 名称翻译。 (by:damiao)
数据由服务端 Script/BuffData.json、RegionData.json 导出为同目录 CSV:
  buffs.csv   : id,name,max_level,type
  regions.csv : area,region,name
名称为官方英文 InternalName(客户端无中文本地化资源), 比纯数字 ID 更易识别。
"""
import csv
import os
import sys


def _data_dir():
    """兼容 Nuitka 打包(数据文件随包解压在 __compiled__ 资源目录)与脚本运行。"""
    try:
        import __compiled__  # noqa: F401
        base = os.path.dirname(os.path.abspath(sys.argv[0]))
        for cand in (base, os.path.join(base, 'gamedata'),
                     os.path.dirname(os.path.abspath(__file__))):
            if os.path.exists(os.path.join(cand, 'buffs.csv')):
                return cand
    except ImportError:
        pass
    return os.path.dirname(os.path.abspath(__file__))


_DIR = _data_dir()

# 常见 buff 关键词中文标注(英文标识符 -> 中文大意), 命中子串即附加
_BUFF_CN = [
    ('Warrior', '战士'), ('Guardian', '守护者'), ('Rogue', '刺客'),
    ('Sorceress', '魔法师'), ('Warlock', '术士'), ('Archer', '神射手'),
    ('stun', '眩晕'), ('slow', '减速'), ('speed', '速度'), ('poison', '中毒'),
    ('burn', '燃烧'), ('bleed', '流血'), ('freeze', '冰冻'), ('sleep', '睡眠'),
    ('fear', '恐惧'), ('silence', '沉默'), ('root', '定身'), ('arrest', '定身'),
    ('shield', '护盾'), ('heal', '治疗'), ('hot', '持续治疗'), ('dot', '持续伤害'),
    ('buff', '增益'), ('debuff', '减益'), ('defense', '防御'), ('attack', '攻击'),
    ('critical', '暴击'), ('hp', '生命'), ('cp', 'CP'), ('exp', '经验'),
    ('potion', '药水'), ('bless', '祝福'), ('resurrect', '复活'), ('invincible', '无敌'),
    ('berserk', '狂暴'), ('rage', '狂怒'), ('fire', '火'), ('ice', '冰'),
    ('lightning', '雷'), ('holy', '神圣'), ('dark', '暗'),
]


def _read_csv(name):
    path = os.path.join(_DIR, name)
    if not os.path.exists(path):
        return []
    with open(path, 'r', encoding='utf-8-sig', newline='') as fp:
        return list(csv.DictReader(fp))


class GameData:
    def __init__(self):
        self.buffs = []        # [(id,name,maxlv,cn)] 仅“可施加增益”(默认字典)
        self.all_buffs = []    # 全部 buff(含内部状态/被动/DEBUFF触发)
        self.buff_by_id = {}
        self.regions = []      # [(area:int, region:int, name)]
        self.item_by_id = {}   # class_id(int) -> dict(items.csv)
        self._load()

    def _load(self):
        # 权威物品表(由服务端 ItemData.json 导出): 校验附件 class_id / 装备耐久
        for row in _read_csv('items.csv'):
            try:
                iid = int(row['id'])
            except (KeyError, ValueError):
                continue
            self.item_by_id[iid] = row
        for row in _read_csv('buffs.csv'):
            try:
                bid = int(row['id'])
            except (KeyError, ValueError):
                continue
            name = row.get('name', '')
            maxlv = row.get('max_level', '1')
            cn = self._buff_hint(name)
            tup = (bid, name, maxlv, cn)
            self.buff_by_id[bid] = (name, maxlv, cn)
            self.all_buffs.append(tup)
            # castable=1: 可主动施加的增益(Type=1/可见/非死亡解除)
            if str(row.get('castable', '1')) == '1':
                self.buffs.append(tup)
        for row in _read_csv('regions.csv'):
            try:
                a = int(row['area']); r = int(row['region'])
            except (KeyError, ValueError):
                continue
            self.regions.append((a, r, row.get('name', '')))

    @staticmethod
    def _buff_hint(name):
        low = name.lower()
        hits = [cn for k, cn in _BUFF_CN if k.lower() in low]
        # 去重保序
        out = []
        for h in hits:
            if h not in out:
                out.append(h)
        return '/'.join(out[:4])

    # ---------------- Item (权威物品表) ----------------
    def item_meta(self, class_id):
        """返回 items.csv 中该 class_id 的整行 dict; 不存在返回 None。"""
        try:
            return self.item_by_id.get(int(class_id))
        except (TypeError, ValueError):
            return None

    def is_equipment(self, class_id):
        m = self.item_meta(class_id)
        return bool(m) and str(m.get('type', '')) in ('2', '3')

    # ---------------- Buff ----------------
    def buff_name(self, bid):
        info = self.buff_by_id.get(int(bid))
        if not info:
            return ''
        name, maxlv, cn = info
        return f'{name} {("["+cn+"]") if cn else ""}'.strip()

    def search_buffs(self, kw, limit=400, show_all=False):
        kw = (kw or '').strip().lower()
        src = self.all_buffs if show_all else self.buffs
        out = []
        for bid, name, maxlv, cn in src:
            text = f'{bid} {name} {cn}'.lower()
            if not kw or kw in text:
                out.append((bid, name, maxlv, cn))
                if len(out) >= limit:
                    break
        return out

    # ---------------- Region ----------------
    def region_name(self, region, area=None):
        """region 在多个 area 下重名, 指定 area 则精确; 否则返回全部候选。"""
        region = int(region)
        hits = [(a, r, n) for a, r, n in self.regions if r == region
                and (area is None or a == int(area))]
        return hits

    def search_regions(self, kw, area=None, limit=300):
        kw = (kw or '').strip().lower()
        out = []
        for a, r, n in self.regions:
            if area is not None and a != int(area):
                continue
            text = f'{a} {r} {n}'.lower()
            if not kw or kw in text:
                out.append((a, r, n))
                if len(out) >= limit:
                    break
        return out
