# -*- coding: utf-8 -*-
"""生成 Rust 端到端夹具：对多个真实包做各类名称表编辑，保存 (输入, 编辑, 期望输出)。

每个用例目录包含 in.bin / expect.bin / ident.bin / backfill.csv / meta.json，
分别供 tests/fixture.rs（重命名表）与 tests/csv_fixture.rs（CSV 回填）使用。

用法：python make_fixtures.py <解密后的 .u.out 目录>
未附带任何游戏资源文件，需自行准备测试用 .u 包（解密后为 .u.out）。
"""
import os, sys, json, csv, shutil
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 指向 decrypt-tool/python
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'python'))
import u_patch as up
import u_package as upk

OUT = os.path.dirname(os.path.abspath(__file__))
TESTDIR = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(OUT), 'samples')

cases = [
    ("sbscene", os.path.join(TESTDIR, "SBScene.u.out")),
    ("fire", os.path.join(TESTDIR, "Fire.u.out")),
    ("gamecn", os.path.join(TESTDIR, "SBGameDataScriptCN.u.out")),
]

def edits_for(data, items):
    # 选若干条目做不同类型编辑
    narrow = next((it for it in items if not it['wide'] and 6 <= it['units'] <= 14), items[10])
    wide = next((it for it in items if it['wide'] and len(it['text']) >= 3), items[5])
    short = items[2] if len(items) > 2 else items[0]
    m = {
        narrow['index']: narrow['text'] + '_LONGX',     # 窄->加长
        wide['index']: wide['text'][:max(1, len(wide['text']) - 2)],  # 宽->缩短
        short['index']: '',                              # 清空
    }
    # 找一个窄条目改中文（窄->宽翻转）
    for it in items:
        if not it['wide'] and it['units'] > 2:
            m[it['index']] = '中文测试ABC'
            break
    # 只保留真正改变文本的条目，保证 Python 重建与 CSV 回填的编辑集合完全一致
    byidx = {it['index']: it['text'] for it in items}
    return {str(k): v for k, v in m.items() if v != byidx.get(k)}


def write_backfill(case_dir, items, edits):
    """按 Rust 端 csvio 的列名约定导出回填 CSV：名称表索引 / 原文 / 文本。
    原文列用于判定「未被改动」的行，与 Python 参考实现保持一致。"""
    byidx = {int(it['index']): it for it in items}
    path = os.path.join(case_dir, "backfill.csv")
    with open(path, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.writer(f)
        w.writerow(["名称表索引", "原文", "文本"])
        for k in sorted(edits, key=int):
            idx = int(k)
            w.writerow([idx, byidx[idx]['text'], edits[k]])

manifest = []
for name, path in cases:
    if not os.path.exists(path):
        print("skip missing", path); continue
    data = open(path, 'rb').read()
    items, hdr, ne = up.parse_names(data)
    edits = edits_for(data, items)
    edits_int = {int(k): v for k, v in edits.items()}
    out, st = up.rebuild_nametable(data, edits_int)
    changed, delta = st['changed'], st['delta']
    case_dir = os.path.join(OUT, name)
    os.makedirs(case_dir, exist_ok=True)
    open(os.path.join(case_dir, "in.bin"), 'wb').write(data)
    open(os.path.join(case_dir, "expect.bin"), 'wb').write(out)
    # 零修改基线
    ident, _ = up.rebuild_nametable(data, {})
    open(os.path.join(case_dir, "ident.bin"), 'wb').write(ident)
    # CSV 回填用夹具（Rust tests/csv_fixture.rs 读取）
    write_backfill(case_dir, items, edits)
    json.dump({"edits": edits, "changed": changed, "delta": delta,
               "name_count": len(items)},
              open(os.path.join(case_dir, "meta.json"), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)
    manifest.append(name)
    print("%-9s names=%d changed=%d delta=%d %d->%d" %
          (name, len(items), changed, delta, len(data), len(out)))
json.dump(manifest, open(os.path.join(OUT, "manifest.json"), 'w'), indent=2)
print("done", manifest)
