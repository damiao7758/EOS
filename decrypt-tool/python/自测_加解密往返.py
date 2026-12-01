# -*- coding: utf-8 -*-
"""
自测脚本 by:damiao
1) 真实样本：解密比对官方 .dec、再加密比对原文件，必须逐字节一致；
2) 任意长度 / 任意内容：解密→改参数(增删改字节)→再加密→再解密，必须无损；
3) .u 二次解析：解密 .u 得到 .u.dec(虚幻包) 后导出名称表 CSV，校验条目数。
4) 文本回写：等长原位替换 / 名称表变长重建(含中文加长缩短、宽窄互转) /
   CSV 导出->改文本->回填 / 回写后加密往返，全部必须无损且结构自洽。
运行: python 自测_加解密往返.py
"""
import os
import csv
import random
import tempfile
import eos_crypto as ec
import u_package as up
import u_patch as upa

HERE = os.path.dirname(os.path.abspath(__file__))
random.seed(20261020)
ok_all = True


def check(name, cond):
    global ok_all
    ok_all &= cond
    print(("  [OK] " if cond else "  [失败] ") + name)


# 1) 官方样本逐字节往返
print("1) 官方样本加解密逐字节一致")
pairs = [("build.ini", "build.ini.dec"), ("Engine.int", "Engine.int.dec"),
         ("Core.int", "Core.int.dec"), ("eos.int", "eos.int.dec")]
for en, de in pairs:
    enc = open(os.path.join(HERE, en), "rb").read()
    plain = open(os.path.join(HERE, de), "rb").read()
    check(f"{en} 解密=={de}", ec.decrypt_bytes(enc) == plain)
    check(f"{de} 再加密=={en}", ec.encrypt_bytes(plain) == enc)

# 2) 任意长度 + 改长度往返
print("2) 任意长度/改参数 往返无损")
for length in list(range(0, 40)) + [60, 63, 64, 65, 1000, 65537]:
    blob = bytes(random.randrange(256) for _ in range(length))
    check(f"len={length}", ec.decrypt_bytes(ec.encrypt_bytes(blob)) == blob)
plain = bytearray(ec.decrypt_bytes(open(os.path.join(HERE, "build.ini"), "rb").read()))
for label, m in [
    ("改值", lambda b: (b.__setitem__(5, 90), b)[1]),
    ("加长9字节", lambda b: b + b"EXTRA1234"),
    ("缩短11字节", lambda b: b[:-11]),
]:
    b = bytearray(m(plain))
    check(f"build.ini {label}", ec.decrypt_bytes(ec.encrypt_bytes(bytes(b))) == bytes(b))
b = bytearray(plain); b[10:10] = b"<<<INSERT>>>"
check("build.ini 中部插入", ec.decrypt_bytes(ec.encrypt_bytes(bytes(b))) == bytes(b))

# 3) .u 二次解析（若有大样本）
print("3) .u 解密 + 虚幻包名称表 CSV")
u_path = os.path.join(HERE, "SBGameDataScriptCN.u")
if os.path.exists(u_path):
    pkg = ec.decrypt_bytes(open(u_path, "rb").read())
    check(".u 解密后是虚幻包", up.is_ue_package(pkg))
    tmp = os.path.join(tempfile.gettempdir(), "_selftest_nametable.csv")
    info = up.export_csv(pkg, tmp, "auto")
    check("名称表条目数=235669", info["name_count"] == 235669)
    check("中文条目数=34031", info["cjk_count"] == 34031)
    os.remove(tmp)
else:
    print("  (跳过：未找到 SBGameDataScriptCN.u)")

# 4) 文本回写：等长替换 / 变长重建 / CSV 回填 / 回写后加密往返
print("4) .u 文本安全回写")
scene_candidates = [
    os.path.join(HERE, "eosTest", "SBScene.u.out"),
    os.path.join(HERE, "eosTest", "SBScene.u.bak.out"),
    os.path.join(HERE, "SBScene.u.out"),
]
scene_path = next((p for p in scene_candidates if os.path.exists(p)), None)
if scene_path:
    sd = open(scene_path, "rb").read()
    sitems = upa.parse_names(sd)[0]
    tgt = next(it for it in sitems if not it["wide"] and 6 <= it["units"] <= 14)
    old, ti = tgt["text"], tgt["index"]

    # 4.1 等长原位替换：长度不变、可读回、超长被拒
    eq = "Z" * len(old)
    s_out, rep = upa.replace_inplace(sd, {old: eq})
    check("等长替换长度不变", len(s_out) == len(sd))
    check("等长替换文本读回", upa.parse_names(s_out)[0][ti]["text"] == eq)
    s_no, _ = upa.replace_inplace(sd, {old: "Z" * (len(old) + 1)})
    check("超长原位替换被拒绝(文件不变)", s_no == sd)

    # 4.2 名称表变长重建：加长/缩短后结构自洽、加密往返
    long_t = old + "EXTRA"
    rb_long, st = upa.rebuild_nametable(sd, {ti: long_t})
    h1, h2 = upa.header_fields(sd), upa.header_fields(rb_long)
    check("重建加长 长度=原+delta", len(rb_long) == len(sd) + st["delta"])
    check("重建加长 文本读回", upa.parse_names(rb_long)[0][ti]["text"] == long_t)
    check("重建加长 表偏移同步", h2["export_off"] == h1["export_off"] + st["delta"]
          and h2["import_off"] == h1["import_off"] + st["delta"])
    check("重建加长 加密往返", ec.decrypt_bytes(ec.encrypt_bytes(rb_long)) == rb_long)
    short_t = old[: max(1, len(old) - 2)]
    rb_short, st2 = upa.rebuild_nametable(sd, {ti: short_t})
    check("重建缩短 长度/读回", len(rb_short) == len(sd) + st2["delta"]
          and upa.parse_names(rb_short)[0][ti]["text"] == short_t)

    # 4.3 零修改自检：必须逐字节相同
    check("零修改重建逐字节相同", upa.rebuild_nametable(sd, {})[0] == sd)

    # 4.4 CSV 导出 -> 改两行 -> 回填；未改的 CSV 必须被判为无修改
    csvp = os.path.join(tempfile.gettempdir(), "_selftest_nm.csv")
    up.export_csv(sd, csvp, "auto")
    try:
        upa.patch_from_csv(sd, csvp)
        check("未修改 CSV 不应回填", False)
    except up.UPackageError:
        check("未修改 CSV 判为无修改", True)
    with open(csvp, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    hd = rows[0]
    ci = hd.index("NameIndex") if "NameIndex" in hd else hd.index("名称表索引")
    ct = hd.index("Text") if "Text" in hd else hd.index("文本")
    rows[9][ct] = rows[9][ct] + "_SELFTEST"
    with open(csvp, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows(rows)
    rb_csv, st3 = upa.patch_from_csv(sd, csvp)
    ri = int(rows[9][ci])
    check("CSV 回填文本正确", upa.parse_names(rb_csv)[0][ri]["text"].endswith("_SELFTEST"))
    check("CSV 回填加密往返", ec.decrypt_bytes(ec.encrypt_bytes(rb_csv)) == rb_csv)
    os.remove(csvp)
else:
    print("  (跳过：未找到 SBScene.u.out 样本)")

# 4.5 中文宽字符：加长/缩短/窄转宽
if os.path.exists(u_path):
    cd = pkg
    citems = upa.parse_names(cd)[0]
    cjk = next(it for it in citems
               if it["wide"] and any("一" <= c <= "鿿" for c in it["text"])
               and len(it["text"]) >= 3)
    ci_idx, ct_old = cjk["index"], cjk["text"]
    cn_long = ct_old + "加长测试"
    rb, stc = upa.rebuild_nametable(cd, {ci_idx: cn_long})
    check("中文加长 文本读回", upa.parse_names(rb)[0][ci_idx]["text"] == cn_long)
    check("中文加长 加密往返", ec.decrypt_bytes(ec.encrypt_bytes(rb)) == rb)
    cn_short = ct_old[:-2]
    rb2, _ = upa.rebuild_nametable(cd, {ci_idx: cn_short})
    check("中文缩短 文本读回", upa.parse_names(rb2)[0][ci_idx]["text"] == cn_short)
    narrow = next(it for it in citems if not it["wide"] and it["units"] > 4)
    rb3, _ = upa.rebuild_nametable(cd, {narrow["index"]: "窄转宽中文"})
    check("窄条目转中文 自动转宽字符读回",
          upa.parse_names(rb3)[0][narrow["index"]]["text"] == "窄转宽中文")

print("\n结果：" + ("全部通过 ✔" if ok_all else "存在失败 ✘"))
raise SystemExit(0 if ok_all else 1)
