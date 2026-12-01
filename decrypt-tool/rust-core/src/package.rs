//! 资源包名称表的解析、等长原位替换与变长重建（逐字节复刻原算法）。

// 包标识小端
const PKG_MAGIC: u32 = 0x9E2A83C1;

#[derive(Clone, Copy, Debug)]
pub struct Header {
    pub version: u16,
    pub licensee: u16,
    pub flags: u32,
    pub name_count: i32,
    pub name_off: i32,
    pub exp_count: i32,
    pub exp_off: i32,
    pub imp_count: i32,
    pub imp_off: i32,
    pub heritage_count: i32,
    pub heritage_off: i32,
}

impl Header {
    pub fn from_data(data: &[u8]) -> Result<Header, i32> {
        if data.len() < 64 {
            return Err(20);
        }
        let magic = u32::from_le_bytes([data[0], data[1], data[2], data[3]]);
        if magic != PKG_MAGIC {
            return Err(1);
        }
        let u32at = |o: usize| {
            u32::from_le_bytes([data[o], data[o + 1], data[o + 2], data[o + 3]]) as i32
        };
        Ok(Header {
            version: u16::from_le_bytes([data[4], data[5]]),
            licensee: u16::from_le_bytes([data[6], data[7]]),
            flags: u32::from_le_bytes([data[8], data[9], data[10], data[11]]),
            name_count: u32at(12),
            name_off: u32at(16),
            exp_count: u32at(20),
            exp_off: u32at(24),
            imp_count: u32at(28),
            imp_off: u32at(32),
            heritage_count: u32at(36),
            heritage_off: u32at(40),
        })
    }
}

#[derive(Clone, Debug)]
pub struct NameItem {
    pub index: usize,
    pub wide: bool,
    pub units: usize,
    pub head_start: usize,
    pub data_start: usize,
    pub str_at: usize,
    pub flags_at: usize,
    pub text: String,
}

fn is_cjk(c: char) -> bool {
    ('\u{4e00}'..='\u{9fff}').contains(&c)
}

/// 读取长度前缀（首字节 bit7=宽字符，bit6=续位；续字节低7位拼接）。
pub fn read_head(data: &[u8], pos: usize) -> Result<(bool, usize, usize), i32> {
    let b0 = *data.get(pos).ok_or(21)?;
    let wide = b0 & 0x80 != 0;
    let mut length = (b0 & 0x3F) as usize;
    let mut ds = pos + 1;
    let mut cont = b0 & 0x40 != 0;
    let mut shift = 6u32;
    while cont {
        let b = *data.get(ds).ok_or(21)?;
        length |= ((b & 0x7F) as usize) << shift;
        cont = b & 0x80 != 0;
        ds += 1;
        shift += 7;
    }
    Ok((wide, length, ds))
}

fn decode_text(data: &[u8], ds: usize, units: usize, wide: bool) -> String {
    if wide {
        let raw = units * 2;
        let mut units16: Vec<u16> = Vec::with_capacity(units);
        for i in (0..raw).step_by(2) {
            units16.push(u16::from_le_bytes([data[ds + i], data[ds + i + 1]]));
        }
        // 含结尾 U+0000，解码前去掉
        if units16.last() == Some(&0) {
            units16.pop();
        }
        String::from_utf16_lossy(&units16)
    } else {
        // 窄字符为 latin1（0x00..0xFF 全部保真，对应 Python .decode("latin1")）。
        // 长度含结尾 0x00，解码去掉末尾 1 字节（对应 Python end-1）。
        let raw = if units > 0 { units - 1 } else { 0 };
        let s: String = data[ds..ds + raw].iter().map(|&b| b as char).collect();
        s
    }
}

pub fn parse_names(data: &[u8]) -> Result<(Header, Vec<NameItem>, usize), i32> {
    let h = Header::from_data(data)?;
    let mut items = Vec::with_capacity(h.name_count.max(0) as usize);
    let mut pos = h.name_off as usize;
    for i in 0..h.name_count as usize {
        let head_start = pos;
        let (wide, units, ds) = read_head(data, pos)?;
        let raw = if wide { units * 2 } else { units };
        let end = ds + raw;
        if end + 4 > data.len() {
            return Err(21);
        }
        let text = decode_text(data, ds, units, wide);
        items.push(NameItem {
            index: i,
            wide,
            units,
            head_start,
            data_start: ds,
            str_at: ds,
            flags_at: end,
            text,
        });
        pos = end + 4;
    }
    Ok((h, items, pos))
}

/// 名称表统计（对应 parse_package 返回的计数字段）。
pub struct NameStats {
    pub version: u16,
    pub licensee: u16,
    pub name_count: i32,
    pub export_count: i32,
    pub import_count: i32,
    pub wide_count: usize,
    pub cjk_count: usize,
}

fn has_cjk(s: &str) -> bool {
    s.chars().any(|c| ('\u{4e00}'..='\u{9fff}').contains(&c))
}

/// 严格解析名称表：复刻 parse_package 的边界校验（长度 0、ANSI/宽字符结尾与越界）。
/// 单遍构造，成功返回统计与条目。
pub fn parse_strict(data: &[u8]) -> Result<(NameStats, Vec<NameItem>), i32> {
    let h = Header::from_data(data)?;
    let mut names: Vec<NameItem> = Vec::with_capacity(h.name_count.max(0) as usize);
    let mut pos = h.name_off as usize;
    for i in 0..h.name_count as usize {
        let head_start = pos;
        let (wide, units, ds) = read_head(data, pos)?;
        if units == 0 {
            return Err(40);
        }
        let end = ds + if wide { units * 2 } else { units };
        if (end as i64) + 4 > h.exp_off as i64 {
            return Err(if wide { 42 } else { 41 });
        }
        if !wide {
            if data[end - 1] != 0 {
                return Err(41);
            }
        } else if data[end - 2..end] != [0, 0] {
            return Err(42);
        }
        let text = decode_text(data, ds, units, wide);
        names.push(NameItem {
            index: i,
            wide,
            units,
            head_start,
            data_start: ds,
            str_at: ds,
            flags_at: end,
            text,
        });
        pos = end + 4;
    }
    let wide_count = names.iter().filter(|it| it.wide).count();
    let cjk_count = names.iter().filter(|it| it.wide && has_cjk(&it.text)).count();
    Ok((
        NameStats {
            version: h.version,
            licensee: h.licensee,
            name_count: h.name_count,
            export_count: h.exp_count,
            import_count: h.imp_count,
            wide_count,
            cjk_count,
        },
        names,
    ))
}


pub fn encode_head(wide: bool, units: usize) -> Vec<u8> {
    let first = if wide { 0x80 } else { 0 };
    let low = units & 0x3F;
    let mut rest = units >> 6;
    if rest == 0 {
        return vec![first | low as u8];
    }
    let mut out = vec![first | 0x40 | low as u8];
    loop {
        let seg = (rest & 0x7F) as u8;
        rest >>= 7;
        if rest > 0 {
            out.push(seg | 0x80);
        } else {
            out.push(seg);
            break;
        }
    }
    out
}

fn encode_text(text: &str, wide: bool) -> Result<(Vec<u8>, usize), i32> {
    if wide {
        // 宽字符为 UTF-16LE，含结尾 U+0000（长度计入单元数）。
        let mut units: Vec<u16> = text.encode_utf16().collect();
        units.push(0);
        let mut body = Vec::with_capacity(units.len() * 2);
        for u in &units {
            body.extend_from_slice(&u.to_le_bytes());
        }
        Ok((body, units.len()))
    } else {
        // 窄字符为 latin1：U+0000..U+00FF 各取低字节，含结尾 0x00。
        // 超出 latin1 范围（如中文）返回 Err(9)，由调用方翻转宽字符。
        let mut b: Vec<u8> = Vec::with_capacity(text.chars().count() + 1);
        for c in text.chars() {
            if (c as u32) > 0xFF {
                return Err(9);
            }
            b.push(c as u8);
        }
        b.push(0);
        let n = b.len();
        Ok((b, n))
    }
}

fn build_entry(text: &str, wide: bool, flags4: &[u8]) -> Result<Vec<u8>, i32> {
    let (body, units) = encode_text(text, wide)?;
    let mut e = encode_head(wide, units);
    e.extend_from_slice(&body);
    e.extend_from_slice(flags4);
    Ok(e)
}

// ---------- 紧凑有符号索引 ----------

fn ci_read(buf: &[u8], pos: &mut usize) -> Result<i64, i32> {
    // 与 Python _ci_read 逐位对齐：
    // 首字节：bit7=符号 neg，bit6=续位 cont，低 6 位为值；
    // 后续字节：bit7=续位，低 7 位为值（首段后每段 7 位）。
    let b0 = *buf.get(*pos).ok_or(21)?;
    *pos += 1;
    let neg = b0 & 0x80 != 0;
    let mut cont = b0 & 0x40 != 0;
    let mut v: i64 = (b0 & 0x3F) as i64;
    let mut sh = 6i32;
    while cont {
        let b = *buf.get(*pos).ok_or(21)?;
        *pos += 1;
        cont = b & 0x80 != 0;
        v |= ((b & 0x7F) as i64) << sh;
        sh += 7;
    }
    Ok(if neg { -v } else { v })
}

// ---------- 变长重建 ----------

fn rebuild_with_shift(
    data: &[u8],
    items: &[NameItem],
    new_blob: &[u8],
    delta: i64,
) -> Result<Vec<u8>, i32> {
    let (_h0, _i0, name_end) = parse_names(data)?;
    let h = Header::from_data(data)?;
    let n = h.name_off as usize;
    let objects = &data[name_end..h.imp_off as usize];
    let imports = &data[h.imp_off as usize..h.exp_off as usize];
    let exports_block = &data[h.exp_off as usize..];

    let new_imp_off = n + new_blob.len() + objects.len();
    let new_exp_off = new_imp_off + imports.len();

    let cap = if delta >= 0 {
        data.len().saturating_add(delta as usize)
    } else {
        data.len()
    };
    let mut out = Vec::with_capacity(cap);
    out.extend_from_slice(&data[..n]);
    out.extend_from_slice(new_blob);
    out.extend_from_slice(objects);
    out.extend_from_slice(imports);

    // data_end 必须是【旧】import_off（对应 Python ioff），不是新导出表偏移。
    let mut shifted = shift_export_block(
        exports_block,
        h.exp_count as usize,
        name_end,
        h.imp_off as i64,
        delta,
    )?;
    out.append(&mut shifted);

    // @16 name_off 不变，@24 export_off、@32 import_off 各 +delta
    struct_pack_i32(&mut out, 16, h.name_off);
    struct_pack_i32(&mut out, 24, new_exp_off as i32);
    struct_pack_i32(&mut out, 32, new_imp_off as i32);
    Ok(out)
}

fn struct_pack_i32(out: &mut [u8], at: usize, v: i32) {
    out[at..at + 4].copy_from_slice(&v.to_le_bytes());
}

fn shift_export_block(
    block: &[u8],
    count: usize,
    name_end: usize,
    data_end: i64,
    delta: i64,
) -> Result<Vec<u8>, i32> {
    // 记录布局：4 个 CI 索引 + 8 字节 flags + SerialSize(CI) + [SerialOffset(变长CI)]。
    // 导出块本身无 count 头，count 来自头部 export_count，记录从 pos=0 开始。
    // 仅当 SerialOffset 落在对象数据区 [name_end, data_end) 时，在其原始宽度内重写。
    let total = block.len();
    let mut out = block.to_vec();
    let mut pos = 0usize;
    let mut n = 0usize;
    while n < count && pos < total {
        // 4 个紧凑索引，逐个跳过原始字节
        for _ in 0..4 {
            ci_read(block, &mut pos)?;
        }
        // 8 字节 flags
        pos += 8;
        // SerialSize（CI）
        ci_read(block, &mut pos)?;
        // SerialOffset（可能不存在）
        let off_pos = pos;
        if pos < total {
            let mut after = pos;
            let cand = ci_read(block, &mut after)?;
            let w = after - off_pos;
            let in_obj = (name_end as i64) <= cand && cand < data_end && after <= total;
            if in_obj {
                let newv = cand + delta;
                let nb = ci_write_fixed(newv, w).ok_or(21)?;
                if nb.len() != w {
                    return Err(21);
                }
                out[off_pos..off_pos + w].copy_from_slice(&nb);
                // 与参考实现严格一致：仅当偏移确实落在对象区时才推进 pos；
                // 否则 pos 停在 off_pos，下一条记录从此处重新解析。
                pos = after;
            }
        }
        n += 1;
    }
    if n != count {
        return Err(21);
    }
    Ok(out)
}

// 定宽 CI：首字节低 6 位 + bit6 续位(多字节时)；其后每字节低 7 位 + bit7 续位。
// 与 Python _ci_write_fixed 逐字节一致，并校验读回一致。
fn ci_write_fixed(value: i64, width: usize) -> Option<Vec<u8>> {
    if width == 0 {
        return None;
    }
    let neg = value < 0;
    let v = value.unsigned_abs();
    let mut bs = vec![0u8; width];
    bs[0] = (v as u8 & 0x3F) | if neg { 0x80 } else { 0 };
    if width > 1 {
        bs[0] |= 0x40;
    }
    let mut r = v >> 6;
    for k in 1..width {
        bs[k] = (r as u8) & 0x7F;
        r >>= 7;
        if k < width - 1 {
            bs[k] |= 0x80;
        }
    }
    if r != 0 {
        return None;
    }
    // 校验读回一致
    let mut p = 0usize;
    let chk = ci_read(&bs, &mut p).ok()?;
    if chk != value || p != width {
        return None;
    }
    Some(bs)
}

/// 重建名称表；edits: (名称索引或原文匹配, 新文本)。这里按调用方构造好的
/// (索引 -> 新文本) 映射应用，未提供的条目原样重建。
pub fn rebuild_nametable(
    data: &[u8],
    edits: &std::collections::HashMap<usize, String>,
) -> Result<(Vec<u8>, i32, usize), i32> {
    let (h, items, name_end) = parse_names(data)?;

    let mut new_blob: Vec<u8> = Vec::new();
    let mut changed = 0usize;
    let mut wide_count = 0usize;

    for it in &items {
        let new_text = edits
            .get(&it.index)
            .cloned()
            .unwrap_or_else(|| it.text.clone());
        // wide 默认沿用原条目；仅当窄 latin1 编码失败（如中文）才翻转宽字符。
        let mut wide = it.wide;
        if !wide && encode_text(&new_text, false).is_err() {
            wide = true;
            wide_count += 1;
        }
        let flags4 = &data[it.flags_at..it.flags_at + 4];
        let e = build_entry(&new_text, wide, flags4)?;
        new_blob.extend_from_slice(&e);
        if edits.contains_key(&it.index) && new_text != it.text {
            changed += 1;
        }
    }

    let old_blob_len = name_end - h.name_off as usize;
    let delta = new_blob.len() as i64 - old_blob_len as i64;
    let _ = wide_count;

    if delta == 0 {
        let mut out = data.to_vec();
        out[h.name_off as usize..h.name_off as usize + new_blob.len()].copy_from_slice(&new_blob);
        Ok((out, 0, changed))
    } else {
        let out = rebuild_with_shift(data, &items, &new_blob, delta)?;
        Ok((out, delta as i32, changed))
    }
}

fn _name_end_of(data: &[u8], h: &Header) -> Result<usize, i32> {
    let (_h2, _i2, end) = parse_names(data)?;
    let _ = h;
    Ok(end)
}

/// 零修改自检：空编辑时重建结果必须与输入逐字节相同。
pub fn identity_check(data: &[u8]) -> bool {
    match rebuild_nametable(data, &std::collections::HashMap::new()) {
        Ok((out, delta, _)) => delta == 0 && out == data,
        Err(_) => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ci_roundtrip(v: i64) {
        // 原偏移字段常见 2~3 字节定宽
        for w in [2usize, 3, 4, 6] {
            if let Some(b) = ci_write_fixed(v, w) {
                assert_eq!(b.len(), w, "fixed width {}", w);
                let mut p = 0usize;
                if let Ok(r) = ci_read(&b, &mut p) {
                    if r == v {
                        return;
                    }
                }
            }
        }
        panic!("ci roundtrip failed {}", v);
    }

    #[test]
    fn compact_index_roundtrip() {
        for &v in &[0i64, 1, -1, 5, -5, 100, -100, 5000, -5000, 1_000_000] {
            ci_roundtrip(v);
        }
    }

    #[test]
    fn head_encode_decode() {
        for &(w, u) in &[(false, 1usize), (true, 4), (false, 63), (true, 64), (false, 500), (true, 4000)] {
            let e = encode_head(w, u);
            let (w2, u2, _) = read_head(&e, 0).unwrap();
            assert_eq!((w, u), (w2, u2));
        }
    }
}
