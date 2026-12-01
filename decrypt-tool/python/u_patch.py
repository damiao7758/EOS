# -*- coding: utf-8 -*-
"""
游戏资源包(.u) 文本修改模块
==========================
在解密后的资源包二进制上做“可安全回写”的文本修改，改完可用加密模块加密回去。

两种方式：
  · replace_inplace 等长原位替换：新文本编码后不大于旧文本，原地覆盖，
    长度与位置完全不变，结构零风险；名称表与数据区内联文本都适用。
  · rebuild_nametable 名称表变长重建：依据“对象按名称索引引用、改长度只需
    整体平移并修正绝对偏移”的原理重建名称表；带“零修改必须逐字节相同”的硬自检。

仅处理文本，不处理数值属性。by:damiao
"""
import csv
import io
import struct

from u_package import _read_head, is_ue_package, UPackageError


def _read_csv_rows(csv_path):
    """读取被 Excel/WPS 另存过的 CSV，自动兼容 UTF-8(含/不带BOM)、UTF-16、
    中文系统常见的 ANSI(GBK/GB18030)，并兼容制表符分隔的“Unicode 文本”。"""
    with open(csv_path, "rb") as f:
        raw = f.read()
    if not raw:
        raise UPackageError("CSV 内容为空。")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16")
    elif raw.startswith(b"\xef\xbb\xbf"):
        text = raw.decode("utf-8-sig")
    else:
        text = None
        for enc in ("utf-8", "gbk", "gb18030", "cp1252"):
            try:
                cand = raw.decode(enc)
            except UnicodeDecodeError:
                continue
            head = cand.splitlines()[0] if cand.splitlines() else ""
            low = head.lower()
            if ("名称表索引" in head) or ("nameindex" in low) or ("文本" in head) \
                    or ("text" in low and "," in head):
                text = cand
                break
        if text is None:
            text = raw.decode("gb18030", errors="replace")
    first = text.splitlines()[0] if text.splitlines() else ""
    delim = "\t" if first.count("\t") > first.count(",") else ","
    return list(csv.reader(io.StringIO(text), delimiter=delim))


def encode_text(text, wide):
    if wide:
        return text.encode("utf-16-le")
    return text.encode("latin-1")


def _safe_encode(text, wide):
    try:
        return encode_text(text, wide)
    except UnicodeEncodeError:
        return None


# ----------------------------------------------------------------------------
# 头部 / 名称表布局
# ----------------------------------------------------------------------------
def header_fields(data):
    (flags, nc, noff, ec, eoff, ic, ioff, hc, hoff) = struct.unpack_from("<I8i", data, 8)
    return {
        "flags": flags, "name_count": nc, "name_off": noff,
        "export_count": ec, "export_off": eoff,
        "import_count": ic, "import_off": ioff,
        "heritage_count": hc, "heritage_off": hoff,
    }


def parse_names(data):
    """返回 (items, hdr, name_table_end)。items 为每条名称的精确位置信息。"""
    if not is_ue_package(data):
        raise UPackageError("这不是可解析的游戏资源包，请先解密后再修改。")
    hdr = header_fields(data)
    items = []
    pos = hdr["name_off"]
    for i in range(hdr["name_count"]):
        head_start = pos
        wide, units, ds = _read_head(data, pos)
        raw = units * 2 if wide else units
        end = ds + raw                       # 含结尾 0
        tb = data[ds:end - (2 if wide else 1)]
        text = tb.decode("utf-16-le", "replace") if wide else tb.decode("latin1", "replace")
        items.append({
            "index": i, "wide": wide, "units": units,
            "head": (head_start, ds), "str": (ds, end),
            "flags_at": end, "flags": data[end:end + 4], "text": text,
        })
        pos = end + 4
    return items, hdr, pos


# ----------------------------------------------------------------------------
# 方案 A：等长原位替换
# ----------------------------------------------------------------------------
def replace_inplace(data, replacements, pad=b" "):
    if isinstance(replacements, dict):
        pairs = list(replacements.items())
    else:
        pairs = list(replacements)

    out = bytearray(data)
    report = []
    for old, new in pairs:
        if not old or old == new:
            continue
        hits = _find_all_text(out, old)
        if not hits:
            report.append({"old": old, "new": new, "count": 0, "note": "未找到原文"})
            continue
        replaced = 0
        for off, wide, old_b in hits:
            new_b = _safe_encode(new, wide)
            if new_b is None:
                report.append({"old": old, "new": new, "count": 0,
                               "note": "新文本无法用原编码表示"})
                continue
            if len(new_b) > len(old_b):
                report.append({"old": old, "new": new, "count": 0,
                               "note": "新文本更长，等长替换不支持（请用名称表重建）"})
                continue
            out[off:off + len(old_b)] = new_b + pad * (len(old_b) - len(new_b))
            replaced += 1
        if replaced:
            report.append({"old": old, "new": new, "count": replaced, "note": "已原位替换"})
    return bytes(out), report


def _find_all_text(buf, text):
    """返回 [(offset, wide, raw)]，先收集 UTF-16LE，再补非 UTF16 上下文的 latin-1。"""
    hits = []
    woff = set()
    try:
        wb = text.encode("utf-16-le")
        start = 0
        while True:
            i = buf.find(wb, start)
            if i < 0:
                break
            hits.append((i, True, wb)); woff.add(i)
            start = i + 1
    except UnicodeEncodeError:
        pass
    try:
        ab = text.encode("latin-1")
        start = 0
        while True:
            i = buf.find(ab, start)
            if i < 0:
                break
            if i not in woff and not _in_utf16_context(buf, i):
                hits.append((i, False, ab))
            start = i + 1
    except UnicodeEncodeError:
        pass
    return hits


def _in_utf16_context(buf, off):
    return (off + 1 < len(buf) and buf[off + 1] == 0) or (off - 1 >= 0 and buf[off - 1] == 0)


# ----------------------------------------------------------------------------
# 长度前缀编码（重建用）
# ----------------------------------------------------------------------------
def encode_head(wide, units):
    """与解析端 _read_head 严格互逆的变长前缀编码。"""
    first = 0x80 if wide else 0
    # 低 6 位放第 0 段；后续每段 7 位
    low = units & 0x3F
    rest = units >> 6
    if rest == 0:
        return bytes([first | low])
    out = [first | 0x40 | low]
    r = rest
    while True:
        seg = r & 0x7F
        r >>= 7
        if r:
            out.append(seg | 0x80)
        else:
            out.append(seg)
            break
    return bytes(out)


def build_entry_bytes(text, wide, flags4):
    body = encode_text(text, wide)
    if wide:
        raw = body + b"\x00\x00"
        units = len(raw) // 2
    else:
        raw = body + b"\x00"
        units = len(raw)
    return encode_head(wide, units) + raw + flags4


# ----------------------------------------------------------------------------
# 方案 B：名称表变长重建
# ----------------------------------------------------------------------------
def rebuild_nametable(data, edits, require_identity_check=True):
    """edits: {名称索引(int) 或 原文(str): 新文本(str)}。
    返回 (新字节, 统计dict)。先做零修改自检，再应用修改并整体平移、修正偏移。"""
    items, hdr, name_end = parse_names(data)

    by_index = {}
    for k, v in edits.items():
        if isinstance(k, int):
            by_index[k] = v
        else:
            for it in items:
                if it["text"] == k:
                    by_index[it["index"]] = v
                    break

    new_blob = bytearray()
    changed = 0
    for it in items:
        new_text = by_index.get(it["index"], it["text"])
        if new_text != it["text"]:
            changed += 1
        wide = it["wide"]
        # 窄条目(latin-1)容纳不下新文本时，该条目自动翻转为宽字符(UTF-16LE)；
        # 名称按索引引用，单条 wide 位变化不影响其他记录。
        if not wide and _safe_encode(new_text, wide) is None:
            wide = True
        new_blob += build_entry_bytes(new_text, wide, it["flags"])

    old_len = name_end - hdr["name_off"]
    delta = len(new_blob) - old_len

    # 零修改自检：不应用任何编辑时，重建结果必须与原文件逐字节相同
    if not edits:
        if bytes(new_blob) != data[hdr["name_off"]:name_end]:
            raise UPackageError("自检失败：名称表无法逐字节还原，已中止。")
        return data, {"changed": 0, "delta": 0, "old_name_bytes": old_len,
                      "new_name_bytes": old_len, "identity": True}

    if delta == 0:
        # 长度恰好不变：直接替换名称表，其余字节不动
        new_data = bytearray(data)
        new_data[hdr["name_off"]:name_end] = new_blob
    else:
        new_data = _rebuild_with_shift(data, hdr, name_end, items, new_blob, delta)

    if require_identity_check:
        items2, hdr2, end2 = parse_names(bytes(new_data))
        if len(items2) != len(items):
            raise UPackageError("重建后名称条目数变化，已中止。")
        # 编辑后的文本必须能读回
        for idx, new_text in by_index.items():
            if items2[idx]["text"] != new_text:
                raise UPackageError("重建后文本校验失败，已中止。")

    return bytes(new_data), {"changed": changed, "delta": delta,
                             "old_name_bytes": old_len,
                             "new_name_bytes": len(new_blob)}


def _rebuild_with_shift(data, hdr, name_end, items, new_blob, delta):
    """重建文件。实际磁盘布局：
       header | name table | 对象数据区(含heritage GUID) | import表 | export表
    名称表变长 delta 后，其后所有字节整体平移，只需修正：
       头部 export/import 表偏移，以及导出记录里的 SerialOffset。
    heritage 表位于对象数据区内部，随数据区一起平移，不单独切分。
    """
    n = hdr["name_off"]
    eoff, ioff = hdr["export_off"], hdr["import_off"]

    objects = data[name_end:ioff]                # 对象数据区（heritage GUID 也在其中）
    imports = data[ioff:eoff]                    # 导入表（无文件绝对偏移）
    exports = data[eoff:]                        # 导出表 + 末尾表尾

    shifted_exports, _, ok = _shift_export_block(
        exports, hdr["export_count"], name_end, ioff, delta)
    if not ok or len(shifted_exports) != len(exports):
        raise UPackageError("导出表偏移无法安全修正，已中止（未改动文件）。")

    new_imp_off = n + len(new_blob) + len(objects)
    new_exp_off = new_imp_off + len(imports)

    out = bytearray()
    out += data[:n]
    out += new_blob
    out += objects
    out += imports
    out += shifted_exports

    # 头部字段：@16 name_off(不变)，@24 export_off、@32 import_off 各 +delta
    struct.pack_into("<i", out, 16, hdr["name_off"])
    struct.pack_into("<i", out, 24, new_exp_off)
    struct.pack_into("<i", out, 32, new_imp_off)
    return out


def edits_from_csv(csv_path):
    """从导出的名称表 CSV 读取全部文本行。
    返回 {索引(int): (新文本(str), 原文(str)|None)}，是否真改由调用方比对。"""
    rows_out = {}
    rows = _read_csv_rows(csv_path)
    if not rows:
        raise UPackageError("CSV 内容为空。")
    header = [h.strip().lstrip("\ufeff").lower() for h in rows[0]]
    def col(*keys):
        for k in keys:
            for j, h in enumerate(header):
                if k in h:
                    return j
        return None
    ci = col("名称表索引", "nameindex", "index")
    ct = col("文本", "text")
    co = col("原文", "original")
    if ci is None or ct is None:
        raise UPackageError("CSV 缺少索引列或文本列，请使用本工具导出的 CSV。")
    for row in rows[1:]:
        if len(row) <= max(ci, ct):
            continue
        sid = row[ci].strip()
        if not sid.lstrip("-").isdigit():
            continue
        orig = row[co] if (co is not None and len(row) > co) else None
        rows_out[int(sid)] = (row[ct], orig)
    return rows_out


def patch_from_csv(data, csv_path, require_identity_check=True, progress=None):
    """读 CSV 回填到解密后的资源包。
    若 CSV 带“原文/Original”列，以原文为修改基准；否则与包内现文本逐行比对，
    仅把真正变化的行作为修改，避免 CSV 往返的空白/换行噪音误伤。
    返回 (新字节, 统计dict)。"""
    def sanitize(s):
        return s.replace("\r", " ").replace("\n", " ")

    parsed_rows = edits_from_csv(csv_path)          # {索引: (新文本, 原文或None)}
    items, _, _ = parse_names(data)
    current = {it["index"]: it["text"] for it in items}
    edits = {}
    for idx, (new_text, orig) in parsed_rows.items():
        if idx not in current:
            raise UPackageError("CSV 索引 %d 超出名称表范围，请确认 CSV 与包配套。" % idx)
        cur = current[idx]
        # 未改动：与 CSV 原文一致；或仅因导出时换行转空格而与包内文本不同
        untouched = (orig is not None and new_text == orig) or \
                    (new_text == cur) or (new_text == sanitize(cur))
        if not untouched:
            edits[idx] = new_text
        if progress:
            progress(len(edits), len(parsed_rows))
    if not edits:
        raise UPackageError("CSV 中没有检测到相对原文的修改，无需回填。")
    return rebuild_nametable(data, edits, require_identity_check)


def _ci_read(buf, pos):
    b = buf[pos]; neg = b & 0x80; cont = b & 0x40
    v = b & 0x3F; sh = 6; p = pos + 1
    while cont:
        b = buf[p]; cont = b & 0x80; v |= (b & 0x7F) << sh; sh += 7; p += 1
    return (-v if neg else v), p, p - pos


def _ci_write(value):
    neg = value < 0
    v = abs(value)
    out = [v & 0x3F | (0x80 if neg else 0)]
    r = v >> 6
    while r:
        out.append(r & 0x7F); r >>= 7
    for k in range(len(out) - 1):
        out[k] |= 0x40 if k == 0 else 0x80
    return bytes(out)


def _shift_export_block(block, count, name_end, data_end, delta):
    """把导出表中指向对象数据区的 SerialOffset 就地 +delta，其余字节原样保留。

    记录布局：4 个索引(各自原始变长编码，可能含冗余续位) + 8 字节 flags
    + SerialSize + [SerialOffset]。这里不重新编码索引，只逐字段跳过其原始字节，
    仅当确认存在 SerialOffset 时，在其原始字节宽度内重写数值（宽度必须保持不变，
    否则报错中止），从而保证除目标偏移外所有字节与原文件完全一致。
    返回 (新导出表(含原表尾), b'', 是否成功)。"""
    total = len(block)
    out = bytearray(block)
    pos = 0
    n = 0
    try:
        while n < count and pos < total:
            idx_spans = []
            for _ in range(4):
                _, after, w = _ci_read(block, pos)
                idx_spans.append((pos, w))
                pos = after
            pos += 8                                   # flags
            _, pos, _ = _ci_read(block, pos)           # SerialSize
            off_pos = pos
            if pos < total:
                cand, after, w = _ci_read(block, pos)
                if name_end <= cand < data_end and after <= total:
                    # 该 SerialOffset 存在；在原宽度内重写
                    newv = cand + delta
                    newbytes = _ci_write_fixed(newv, w)
                    if newbytes is None or len(newbytes) != w:
                        return block, b"", False
                    out[off_pos:off_pos + w] = newbytes
                    pos = after
            n += 1
    except (IndexError, struct.error):
        return block, b"", False
    if n != count:
        return block, b"", False
    return bytes(out), b"", True


def _ci_write_fixed(value, width):
    """把有符号紧凑索引编码为“恰好 width 字节”（非规范但匹配文件的定宽写法）。
    首字节低6位 + 续位；中间字节低7位 + 续位(bit7)；末字节低7位。"""
    neg = value < 0
    v = abs(value)
    bs = bytearray(width)
    bs[0] = (v & 0x3F) | (0x80 if neg else 0)
    if width > 1:
        bs[0] |= 0x40
    r = v >> 6
    for k in range(1, width):
        bs[k] = r & 0x7F
        r >>= 7
        if k < width - 1:
            bs[k] |= 0x80
    if r != 0:
        return None
    # 校验读回一致
    chk, _, w = _ci_read(bytes(bs), 0)
    if chk != value or w != width:
        return None
    return bytes(bs)
