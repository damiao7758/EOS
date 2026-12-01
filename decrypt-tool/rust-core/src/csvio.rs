//! CSV 读取：自动兼容 UTF-8(含/不带 BOM)、UTF-16LE/BE、GBK/GB18030、CP1252，
//! 并兼容制表符分隔的“Unicode 文本”。逐字节复刻原 Python `_read_csv_rows` /
//! `edits_from_csv` 的探测与列匹配规则。

use encoding_rs::{GBK, GB18030, UTF_16BE, UTF_16LE, UTF_8, WINDOWS_1252};

/// 解码 CSV 原始字节为文本，规则与原实现一致。
fn decode(raw: &[u8]) -> Result<String, i32> {
    if raw.is_empty() {
        return Err(31);
    }
    if raw.starts_with(&[0xff, 0xfe]) {
        let (s, _enc, _err) = UTF_16LE.decode(&raw[2..]);
        let mut s = s.into_owned();
        if s.starts_with('\u{feff}') {
            s.remove(0);
        }
        return Ok(s);
    }
    if raw.starts_with(&[0xfe, 0xff]) {
        let (s, _enc, _err) = UTF_16BE.decode(&raw[2..]);
        let mut s = s.into_owned();
        if s.starts_with('\u{feff}') {
            s.remove(0);
        }
        return Ok(s);
    }
    if raw.starts_with(&[0xef, 0xbb, 0xbf]) {
        let (s, _enc, _err) = UTF_8.decode(&raw[3..]);
        return Ok(s.into_owned());
    }

    // 依次尝试严格解码，命中表头关键字即采用。
    for enc in [UTF_8, GBK, GB18030, WINDOWS_1252] {
        let (cow, _enc, had_errors) = enc.decode(raw);
        if had_errors {
            continue;
        }
        let cand = cow.as_ref();
        let head = cand.lines().next().unwrap_or("");
        let low = head.to_lowercase();
        if head.contains("名称表索引")
            || low.contains("nameindex")
            || head.contains("文本")
            || (low.contains("text") && head.contains(','))
        {
            return Ok(cand.to_string());
        }
    }
    // 兜底：GB18030 宽松解码（对应 errors="replace"）。
    let (s, _enc, _err) = GB18030.decode(raw);
    Ok(s.into_owned())
}

/// 单分隔符的 RFC4180 风格解析：支持引号包裹、`""` 转义、字段内换行。
fn parse_csv(text: &str, delim: char) -> Vec<Vec<String>> {
    let chars: Vec<char> = text.chars().collect();
    let mut rows: Vec<Vec<String>> = Vec::new();
    let mut row: Vec<String> = Vec::new();
    let mut field = String::new();
    let mut in_quotes = false;
    let mut i = 0usize;
    let mut started = false; // 是否进入过字段（含空字段行判定）

    while i < chars.len() {
        let c = chars[i];
        if in_quotes {
            if c == '"' {
                if i + 1 < chars.len() && chars[i + 1] == '"' {
                    field.push('"');
                    i += 2;
                    continue;
                }
                in_quotes = false;
                i += 1;
                continue;
            }
            field.push(c);
            i += 1;
            continue;
        }
        match c {
            '"' => {
                in_quotes = true;
                started = true;
            }
            d if d == delim => {
                row.push(std::mem::take(&mut field));
                started = true;
            }
            '\r' => {
                // 与 Python csv 一致：\r\n 与单独 \r 均视为行结束
                if i + 1 < chars.len() && chars[i + 1] == '\n' {
                    i += 1;
                }
                row.push(std::mem::take(&mut field));
                rows.push(std::mem::take(&mut row));
                started = false;
            }
            '\n' => {
                row.push(std::mem::take(&mut field));
                rows.push(std::mem::take(&mut row));
                started = false;
            }
            _ => {
                field.push(c);
                started = true;
            }
        }
        i += 1;
    }
    // 末尾残余字段/行（与 Python csv 行为一致：有内容则收一行）
    if in_quotes || !field.is_empty() || !row.is_empty() || started {
        row.push(field);
        rows.push(row);
    }
    rows
}

/// 读取并解析 CSV 原始字节为行数组。
pub fn read_rows(raw: &[u8]) -> Result<Vec<Vec<String>>, i32> {
    let text = decode(raw)?;
    let first = text.lines().next().unwrap_or("");
    let delim = if first.matches('\t').count() > first.matches(',').count() {
        '\t'
    } else {
        ','
    };
    Ok(parse_csv(&text, delim))
}

fn col_index(header: &[String], keys: &[&str]) -> Option<usize> {
    for k in keys {
        for (j, h) in header.iter().enumerate() {
            let h = h.trim().trim_start_matches('\u{feff}').to_lowercase();
            if h.contains(&k.to_lowercase()) {
                return Some(j);
            }
        }
    }
    None
}

/// 从已解析的 CSV 行中提取 (索引 -> (新文本, 原文或None))。
/// 列名与原实现一致：索引列、文本列、原文列。
pub fn parse_edits(rows: &[Vec<String>]) -> Result<std::collections::HashMap<i64, (String, Option<String>)>, i32> {
    if rows.is_empty() {
        return Err(32);
    }
    let header = &rows[0];
    let ci = col_index(header, &["名称表索引", "nameindex", "index"]);
    let ct = col_index(header, &["文本", "text"]);
    let co = col_index(header, &["原文", "original"]);
    let (ci, ct) = match (ci, ct) {
        (Some(a), Some(b)) => (a, b),
        _ => return Err(33),
    };

    let mut out = std::collections::HashMap::new();
    for row in &rows[1..] {
        if row.len() <= ci.max(ct) {
            continue;
        }
        let sid = row[ci].trim();
        if !is_int_str(sid) {
            continue;
        }
        let idx: i64 = sid.parse().map_err(|_| 34)?;
        let orig = if let Some(o) = co {
            if row.len() > o {
                Some(row[o].clone())
            } else {
                None
            }
        } else {
            None
        };
        out.insert(idx, (row[ct].clone(), orig));
    }
    Ok(out)
}

fn is_int_str(s: &str) -> bool {
    let t = s.strip_prefix('-').unwrap_or(s);
    !t.is_empty() && t.bytes().all(|b| b.is_ascii_digit())
}

fn sanitize(s: &str) -> String {
    s.replace('\r', " ").replace('\n', " ").replace('\t', " ")
}

/// 构建中性名称行：每行 `索引<TAB>宽标记<TAB>文本`，UTF-8（无 BOM、无表头、无分类）。
/// 表头/分类/文件编码等显示层逻辑由 Python 外壳完成，核心不保留任何业务文案。
pub fn build_name_rows(names: &[crate::package::NameItem]) -> Vec<u8> {
    let mut s = String::new();
    for it in names {
        s.push_str(&it.index.to_string());
        s.push('\t');
        s.push(if it.wide { '1' } else { '0' });
        s.push('\t');
        s.push_str(&sanitize(&it.text));
        s.push('\n');
    }
    s.into_bytes()
}

/// 依据 CSV 行与当前名称，计算真正需要回填的 (索引 -> 新文本) 映射。
/// 复刻 patch_from_csv 的 untouched 判定（原文列 / 现文本 / 换行转空格）。
pub fn edits_from_rows(
    rows: &[Vec<String>],
    current: &std::collections::HashMap<i64, String>,
) -> Result<std::collections::HashMap<usize, String>, i32> {
    let parsed = parse_edits(rows)?;
    if parsed.is_empty() {
        return Err(32);
    }
    let mut edits = std::collections::HashMap::new();
    for (idx, (new_text, orig)) in parsed {
        let cur = current.get(&idx).ok_or(35)?;
        let untouched = match &orig {
            Some(o) => &new_text == o,
            None => false,
        } || new_text == *cur
            || new_text == sanitize(cur);
        if !untouched {
            if idx < 0 {
                return Err(35);
            }
            edits.insert(idx as usize, new_text);
        }
    }
    if edits.is_empty() {
        return Err(36);
    }
    Ok(edits)
}
