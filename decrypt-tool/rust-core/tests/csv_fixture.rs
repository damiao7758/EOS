//! CSV 回填端到端：Rust 读多编码 CSV -> 重建资源包，与 Python 参考 expect.bin 逐字节一致。
//! 夹具 backfill.csv 由 fixtures/make_fixtures 的编辑映射生成（UTF-8-sig，含原文列）。

use std::path::Path;

#[path = "../src/csvio.rs"]
mod csvio;
#[path = "../src/package.rs"]
mod package;

fn read(p: &Path) -> Vec<u8> {
    std::fs::read(p).unwrap_or_else(|_| panic!("read {}", p.display()))
}

fn patch(pkg: &[u8], csv_raw: &[u8]) -> Vec<u8> {
    let rows = csvio::read_rows(csv_raw).unwrap();
    let (_stats, names) = package::parse_strict(pkg).unwrap();
    let current: std::collections::HashMap<i64, String> = names
        .iter()
        .map(|it| (it.index as i64, it.text.clone()))
        .collect();
    let edits = csvio::edits_from_rows(&rows, &current).unwrap();
    let (out, _delta, changed) = package::rebuild_nametable(pkg, &edits).unwrap();
    assert!(changed >= 1);
    out
}

#[test]
fn csv_backfill_matches_reference() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("fixtures");
    let manifest_path = root.join("manifest.json");
    // 开源仓库不附带游戏资源；未生成夹具时跳过。
    if !manifest_path.exists() {
        eprintln!("skip: no fixtures, run fixtures/make_fixtures.py first");
        return;
    }
    let manifest = std::fs::read_to_string(manifest_path).unwrap();
    let names: Vec<String> = manifest.split('"').skip(1).step_by(2).map(String::from).collect();
    for name in &names {
        let dir = root.join(name);
        let data = read(&dir.join("in.bin"));
        let expect = read(&dir.join("expect.bin"));
        let csv_raw = read(&dir.join("backfill.csv"));
        let out = patch(&data, &csv_raw);
        assert_eq!(out, expect, "{} csv backfill bytes", name);
    }
}

#[test]
fn name_rows_roundtrip() {
    // 导出为中性 TAB 名称行：行数与名称条目一致，首行可解析回索引/宽标记/文本。
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("fixtures");
    if !root.join("fire").join("in.bin").exists() {
        eprintln!("skip: no fixtures, run fixtures/make_fixtures.py first");
        return;
    }
    let data = read(&root.join("fire").join("in.bin"));
    let (_stats, items) = package::parse_strict(&data).unwrap();
    let rows_bytes = csvio::build_name_rows(&items);
    let text = std::str::from_utf8(&rows_bytes).unwrap();
    let lines: Vec<&str> = text.lines().collect();
    assert_eq!(lines.len(), items.len());
    let first: Vec<&str> = lines[0].split('\t').collect();
    assert_eq!(first[0].parse::<usize>().unwrap(), items[0].index);
    assert_eq!(first[1], if items[0].wide { "1" } else { "0" });
}
