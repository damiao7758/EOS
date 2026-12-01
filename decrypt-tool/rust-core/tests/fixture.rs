//! 端到端夹具：Rust 名称表重建与参考实现逐字节一致。
//!
//! 夹具由 fixtures/make_fixtures.py 生成：每个用例含 in.bin / expect.bin /
//! ident.bin / meta.json。本测试不依赖 serde，直接手写极简 JSON 编辑映射解析。
//!
//! 由于测试运行的当前工作目录由 cargo 设定为 crate 根，夹具位于 ../fixtures。

use std::collections::HashMap;
use std::path::Path;

// 通过 include! 访问 crate 内部模块（测试专用）
#[path = "../src/package.rs"]
mod package;

fn read(p: &Path) -> Vec<u8> {
    std::fs::read(p).unwrap_or_else(|_| panic!("read {}", p.display()))
}

/// 极简解析 meta.json 中的 "edits": { "index": "text", ... }
/// 仅支持 make_fixtures.py 写出的确定格式（ensure_ascii=False，可能含中文）。
fn parse_edits(json_text: &str) -> HashMap<usize, String> {
    let marker = "\"edits\": {";
    let start = json_text.find(marker).unwrap() + marker.len();
    let end = json_text[start..].find('}').unwrap() + start;
    let body = &json_text[start..end];
    let mut out = HashMap::new();
    // 以 "key": "value" 对切分；key 为纯 ASCII 数字，value 可能含转义/中文
    let bytes = body.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        // 找下一个引号开始 key
        if bytes[i] != b'"' {
            i += 1;
            continue;
        }
        let ks = i + 1;
        let ke = body[ks..].find('"').unwrap() + ks;
        let key: usize = body[ks..ke].parse().unwrap();
        // 跳过到 ':' 后的 value 开引号
        let mut p = ke + 1;
        while p < bytes.len() && bytes[p] != b'"' {
            p += 1;
        }
        p += 1; // value 开引号
        let vs = p;
        // value 结束引号（处理 \" 与 \\）
        let mut ve = vs;
        let mut out_str = String::new();
        let mut chars = body[vs..].char_indices().peekable();
        let mut val = String::new();
        // 直接逐字符扫描，遇未转义引号结束
        let vb = &body[vs..];
        let mut ended = None;
        {
            let mut bs = false;
            for (idx, ch) in vb.char_indices() {
                if bs {
                    // 转义
                    match ch {
                        'n' => val.push('\n'),
                        't' => val.push('\t'),
                        'r' => val.push('\r'),
                        '"' => val.push('"'),
                        '\\' => val.push('\\'),
                        other => val.push(other),
                    }
                    bs = false;
                } else if ch == '\\' {
                    bs = true;
                } else if ch == '"' {
                    ended = Some(idx);
                    break;
                } else {
                    val.push(ch);
                }
            }
        }
        let eidx = ended.expect("unterminated value");
        ve = vs + eidx;
        let _ = ve;
        out.insert(key, val);
        i = ve + 1;
        let _ = out_str;
    }
    out
}

#[test]
fn fixtures_match_reference() {
    let root = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("fixtures");
    let manifest_path = root.join("manifest.json");
    // 开源仓库不附带游戏资源；未生成夹具时跳过，而不是失败。
    if !manifest_path.exists() {
        eprintln!("skip: no fixtures, run fixtures/make_fixtures.py first");
        return;
    }
    let manifest = std::fs::read_to_string(manifest_path).unwrap();
    // manifest 是 ["a","b"]，简单提取
    let names: Vec<String> = manifest
        .split('"')
        .skip(1)
        .step_by(2)
        .map(|s| s.to_string())
        .collect();
    assert!(!names.is_empty(), "no fixtures; run make_fixtures.py");

    for name in &names {
        let dir = root.join(name);
        let data = read(&dir.join("in.bin"));
        let expect = read(&dir.join("expect.bin"));
        let ident = read(&dir.join("ident.bin"));
        let meta = std::fs::read_to_string(dir.join("meta.json")).unwrap();
        let edits = parse_edits(&meta);

        // 零修改必须恒等
        assert!(package::identity_check(&data), "{} identity", name);
        let id_out = package::rebuild_nametable(&data, &HashMap::new()).unwrap().0;
        assert_eq!(id_out, ident, "{} ident bytes", name);

        let (out, delta, changed) = package::rebuild_nametable(&data, &edits).unwrap();
        if out != expect {
            let mut shown = 0;
            let mut msg = String::new();
            for i in 0..out.len().max(expect.len()) {
                let a = out.get(i).copied().unwrap_or(0);
                let b = expect.get(i).copied().unwrap_or(0);
                if a != b && shown < 12 {
                    msg.push_str(&format!("@{}:{:02x}!={:02x} ", i, a, b));
                    shown += 1;
                }
            }
            panic!("{} bytes mismatch lens {} vs {} diffs {}", name, out.len(), expect.len(), msg);
        }
        assert_eq!(out, expect, "{} rebuilt bytes mismatch", name);
        assert_eq!(out.len() as i64 - data.len() as i64, delta as i64, "{} delta", name);
        assert!(changed >= 1, "{} expected >=1 changed", name);

        // 再解析重建结果，编辑文本应可读回
        let (_h, items2, _) = package::parse_names(&out).unwrap();
        for (idx, txt) in &edits {
            assert_eq!(&items2[*idx].text, txt, "{} readback idx {}", name, idx);
        }
        println!("{} OK names delta={} changed={}", name, delta, changed);
    }
}
