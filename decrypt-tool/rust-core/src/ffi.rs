//! 唯一对外 C ABI 入口。导出名无语义；错误码为跨语言稳定契约，文案留 Python。
//! 缓冲区型：调用方持有内存，两次调用（out_cap=0 先查所需长度，再填充），
//! 不跨堆转移分配。

use crate::core;
use crate::csvio;
use crate::guard;
use crate::package;
use std::os::raw::{c_int, c_uchar};

// 操作码（无语义编号，避免业务名词进入导出符号/字符串）
const OP_KIND: c_int = 1; // 入参主缓冲：返回 1 字节 0/1
const OP_ENC: c_int = 2; // 生成封装
const OP_DEC: c_int = 3; // 解开封装
const OP_EXPORT: c_int = 4; // 资源包 -> UTF-8-BOM CSV 字节；aux=语言模式
const OP_PATCH: c_int = 5; // 主=资源包，副=CSV 原始字节；返回重建后资源包
const OP_STATS: c_int = 6; // 资源包 -> 64 字节统计（见 write_stats）

type ProgCb = extern "C" fn(done: u64, total: u64, ctx: usize);

/// 入口（唯一导出）。
///
/// # Safety
/// a_buf/a_len 为主输入；b_buf/b_len 为副输入（仅 OP_PATCH 用，可空）；
/// aux 为 NUL 结尾 UTF-8 或空；o_buf 在 o_cap>0 时指向至少 o_cap 字节；
/// o_len 返回实际/所需长度；prog 进度回调或空。
#[no_mangle]
pub unsafe extern "C" fn ec_run(
    op: c_int,
    a_buf: *const c_uchar,
    a_len: u64,
    b_buf: *const c_uchar,
    b_len: u64,
    aux: *const std::os::raw::c_char,
    o_buf: *mut c_uchar,
    o_cap: u64,
    o_len: *mut u64,
    info: *mut i64,
    prog: Option<ProgCb>,
) -> c_int {
    // 第 1 道：入口自检
    if guard::is_unsafe_env() {
        return 6;
    }
    if a_buf.is_null() || o_len.is_null() {
        return 1;
    }
    let a = std::slice::from_raw_parts(a_buf, a_len as usize);
    let b: &[u8] = if b_buf.is_null() || b_len == 0 {
        &[]
    } else {
        std::slice::from_raw_parts(b_buf, b_len as usize)
    };
    let aux_str: Option<String> = if aux.is_null() {
        None
    } else {
        Some(std::ffi::CStr::from_ptr(aux).to_string_lossy().into_owned())
    };

    // 第 2 道：参数解析后
    if guard::is_unsafe_env() {
        return 6;
    }

    let result: Result<Vec<u8>, i32> = match op {
        OP_KIND => Ok(vec![core::is_wrapped(a) as u8]),
        OP_ENC => core::wrap(a, prog.map(|f| f as core::ProgressFn), 0),
        OP_DEC => core::unwrap(a, prog.map(|f| f as core::ProgressFn), 0),
        OP_EXPORT => export_csv_bytes(a, aux_str.as_deref()),
        OP_PATCH => patch_bytes(a, b, info),
        OP_STATS => stats_bytes(a),
        _ => Err(1),
    };

    let bytes = match result {
        Ok(x) => x,
        Err(e) => return e as c_int,
    };

    // 第 3 道：产出前
    if guard::is_unsafe_env() {
        return 6;
    }

    *o_len = bytes.len() as u64;
    if o_cap == 0 {
        return 0; // 仅查询所需长度
    }
    if (o_cap as usize) < bytes.len() || o_buf.is_null() {
        return 1;
    }
    std::ptr::copy_nonoverlapping(bytes.as_ptr(), o_buf, bytes.len());
    0
}

fn export_csv_bytes(data: &[u8], _aux: Option<&str>) -> Result<Vec<u8>, i32> {
    // 仅输出中性名称行（每行：索引<TAB>宽标记<TAB>文本，文本内换行/TAB 已转义）。
    // 表头与分类等显示文案由 Python 外壳生成，避免在原生核心中残留明文。
    let (_stats, names) = package::parse_strict(data)?;
    Ok(csvio::build_name_rows(&names))
}

fn stats_bytes(data: &[u8]) -> Result<Vec<u8>, i32> {
    let (s, _) = package::parse_strict(data)?;
    let mut out = Vec::with_capacity(40);
    out.extend_from_slice(&(s.version as i32).to_le_bytes());
    out.extend_from_slice(&(s.licensee as i32).to_le_bytes());
    out.extend_from_slice(&s.name_count.to_le_bytes());
    out.extend_from_slice(&s.export_count.to_le_bytes());
    out.extend_from_slice(&s.import_count.to_le_bytes());
    out.extend_from_slice(&(s.wide_count as i64).to_le_bytes());
    out.extend_from_slice(&(s.cjk_count as i64).to_le_bytes());
    Ok(out)
}

fn patch_bytes(pkg: &[u8], csv_raw: &[u8], info: *mut i64) -> Result<Vec<u8>, i32> {
    if csv_raw.is_empty() {
        return Err(31);
    }
    let rows = csvio::read_rows(csv_raw)?;
    // 以严格解析得到的当前文本为比对基准；回填映射据此剔除未改行。
    let (_stats, names) = package::parse_strict(pkg)?;
    let current: std::collections::HashMap<i64, String> = names
        .iter()
        .map(|it| (it.index as i64, it.text.clone()))
        .collect();
    let edits = csvio::edits_from_rows(&rows, &current)?;
    let (out, delta, changed) = package::rebuild_nametable(pkg, &edits)?;
    if !info.is_null() {
        unsafe {
            *info = delta as i64;
            *info.add(1) = changed as i64;
        }
    }
    Ok(out)
}
