# -*- coding: utf-8 -*-
"""
游戏资源包(.u) 文本提取模块
==========================
把解密后的资源文件中保存的名称/文本表读取出来，导出成 CSV 供查看。
名称表为 ANSI 与 UTF-16LE 两种编码混合，长度采用变长前缀编码。

by:damiao
"""
import struct
import csv
import re
import os

# 内部识别标识（运行所需，请勿改动）
UE_MAGIC = 0x9E2A83C1


class UPackageError(Exception):
    pass


def _read_head(data, pos):
    """读取一个名称条目的长度前缀，返回 (是否宽字符, 长度单元数, 数据起始位置)。"""
    b0 = data[pos]
    pos += 1
    wide = bool(b0 & 0x80)
    cont = bool(b0 & 0x40)
    length = b0 & 0x3F
    shift = 6
    while cont:
        b = data[pos]
        pos += 1
        cont = bool(b & 0x80)
        length |= (b & 0x7F) << shift
        shift += 7
    return wide, length, pos


def is_ue_package(data):
    return len(data) >= 4 and struct.unpack_from("<I", data, 0)[0] == UE_MAGIC


def _has_cjk(s):
    return any('一' <= c <= '鿿' for c in s)


def parse_package(data, progress=None):
    """解析名称表，返回包含统计信息与名称列表的字典。"""
    if not is_ue_package(data):
        raise UPackageError("这不是可解析的游戏资源包，请先解密后再尝试。")
    magic, ver, lic = struct.unpack_from("<IHH", data, 0)
    (flags, name_count, name_off,
     exp_count, exp_off, imp_count, imp_off, her_count, her_off) = struct.unpack_from("<I8i", data, 8)

    names = []
    pos = name_off
    fail = None
    for i in range(name_count):
        wide, units, ds = _read_head(data, pos)
        if units == 0:
            fail = (i, pos, "长度为0")
            break
        if not wide:
            end = ds + units
            if end + 4 > exp_off or data[end - 1] != 0:
                fail = (i, pos, f"ANSI 边界异常 u={units}")
                break
            names.append((i, False, data[ds:end - 1].decode("latin1")))
        else:
            end = ds + units * 2
            if end + 4 > exp_off or data[end - 2:end] != b"\x00\x00":
                fail = (i, pos, f"宽字符边界异常 u={units}")
                break
            names.append((i, True, data[ds:end - 2].decode("utf-16-le", "replace")))
        pos = end + 4
        if progress and (i & 0xFFFF) == 0:
            progress(i, name_count)
    if fail:
        idx, p, why = fail
        raise UPackageError(f"名称表解析中断于第 {idx} 条(偏移 {p})：{why}")
    if progress:
        progress(name_count, name_count)

    wide_n = sum(1 for _, w, _ in names if w)
    cjk_n = sum(1 for _, w, t in names if w and _has_cjk(t))
    return {
        "version": ver, "licensee": lic,
        "name_count": name_count, "export_count": exp_count, "import_count": imp_count,
        "wide_count": wide_n, "cjk_count": cjk_n,
        "names": names,
    }


def _category_cn(text):
    if '<' in text and '>' in text:
        return "富文本/说明"
    if re.search(r'[A-Za-z_]{4,}', text):
        return "内部标识(含中文)"
    if len(text) <= 10 and not re.search(r'[，。！？、；：]', text):
        return "名称/词条"
    return "描述/句子"


def _category_en(text):
    if '<' in text and '>' in text:
        return "RichText/Tooltip"
    if re.search(r'[A-Za-z_]{4,}\d|_[A-Za-z]', text) and ' ' not in text.strip():
        return "Identifier"
    if ' ' in text.strip() and len(text.strip()) > 18:
        return "Description"
    return "Name/Token"


def export_csv(data, csv_path, lang="auto", progress=None):
    """解析并导出 CSV。lang: auto/cn/en。返回统计 dict。"""
    info = parse_package(data, progress)
    names = info["names"]
    if lang == "auto":
        lang = "cn" if info["cjk_count"] > 50 else "en"
    categorize = _category_cn if lang == "cn" else _category_en
    headers = ["名称表索引", "宽字符", "类别", "原文", "文本"] if lang == "cn" \
        else ["NameIndex", "Wide", "Category", "Original", "Text"]
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(headers)
        for idx, wide, text in names:
            safe = text.replace("\r", " ").replace("\n", " ")
            # “原文”列用于回填时判别修改，请勿改动；在“文本”列编辑即可
            w.writerow([idx, 1 if wide else 0, categorize(text), safe, safe])
    info["lang"] = lang
    info["csv_path"] = csv_path
    return info
