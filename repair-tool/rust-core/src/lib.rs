//! EOS 公网 IP 补丁 —— 原生化核心逻辑（对应 Python 版 make_repair / ip_clean）
//!
//! 设计要点（终态加固方案）：
//! 1) 敏感偏移、原始指令签名、输出后缀均不以明文常量存在，静态 XOR 混淆、用时解码。
//!    生产环境建议把单字节固定 key 换成“与机器/版本绑定的运行时派生 key”，本骨架用
//!    const XOR 仅演示消除明文凭据的做法。
//! 2) 核心不内置任何中文提示 / 作者信息 / 文件名描述，只返回稳定的错误码与数据，
//!    文案由上层 UI 决定 —— 即使本库被逆向，也不会白送一份“需求说明书”。
//! 3) 纯函数 `repair_bytes` 与文件 IO `make_repair` 分离，便于单测与复用。

mod guard;

use std::fs;
use std::os::raw::{c_char, c_int};
use std::path::{Path, PathBuf};

// ---------------------------------------------------------------------------
// 运行时解码的敏感常量（静态 XOR，静态分析时看到的只是密文）
// ---------------------------------------------------------------------------

const XK: u8 = 0x5A;

#[inline(never)]
fn dec<const N: usize>(enc: &[u8; N]) -> [u8; N] {
    // black_box：阻止编译器在编译期把密文常量折叠回明文（否则混淆会被优化掉）
    let key = std::hint::black_box(XK);
    let src = std::hint::black_box(enc);
    let mut out = [0u8; N];
    let mut i = 0;
    while i < N {
        out[i] = src[i] ^ key;
        i += 1;
    }
    out
}

#[inline(never)]
fn dec_u32(enc: &[u8; 4]) -> usize {
    let d = dec(enc);
    u32::from_le_bytes(d) as usize
}

#[inline(never)]
fn dec_str<const N: usize>(enc: &[u8; N]) -> String {
    // 仅用于 ASCII 常量；用时解码到栈/堆上的 String，不在静态区留明文。
    let d = dec(enc);
    String::from_utf8_lossy(&d).into_owned()
}

// A 点：强制宣告 IP
const E_OFF_A: [u8; 4] = [0x94, 0x34, 0xF7, 0x5A];
// B 点：取消网卡 IP 回写
const E_OFF_B: [u8; 4] = [0x0F, 0x35, 0xF7, 0x5A];
// bind / listen 守卫（必须为 FF 15）
const E_GUARD_0: [u8; 4] = [0x32, 0x3F, 0xF7, 0x5A];
const E_GUARD_1: [u8; 4] = [0xE3, 0x3F, 0xF7, 0x5A];
// 原始 6 字节指令签名
const E_ORIG_A: [u8; 6] = [0xA5, 0x4F, 0xC6, 0xE7, 0x08, 0x5A]; // FF 15 9C BD 52 00
const E_ORIG_B: [u8; 6] = [0xD1, 0x1B, 0x5E, 0xD3, 0x1D, 0x5E]; // 8B 41 04 89 47 04
const E_GUARD2: [u8; 2] = [0xA5, 0x4F]; // FF 15
const E_NOP6: [u8; 6] = [0xCA; 6]; // 90*6
// 输出名后缀与可执行扩展名（避免明文 "_repair" / ".exe"）
const E_SUFFIX: [u8; 7] = [0x05, 0x28, 0x3F, 0x2A, 0x3B, 0x33, 0x28]; // _repair
const E_EXE: [u8; 4] = [0x74, 0x3F, 0x22, 0x3F]; // .exe

// ---------------------------------------------------------------------------
// 纯逻辑：IP 校验（对应 Python 内联校验 + ip_clean）
// ---------------------------------------------------------------------------

/// IP 解析错误（稳定错误码，不含敏感文案）
#[repr(i32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum IpError {
    /// 段数不是 4
    BadSegments = 10,
    /// 某段不是数字
    NotNumeric = 11,
    /// 某段超出 0..=255
    OutOfRange = 12,
}

/// 对应 Python：strip -> split(".") -> 逐段 isdigit + 0..=255。
///
/// 刻意保持与 Python `str.isdigit()` 在 ASCII 场景下等价的严格语义：
/// 只接受 0-9，拒绝空白、符号、Unicode 数字、空段。
pub fn ip_clean(input: &str) -> Result<[u8; 4], IpError> {
    let s = input.trim();
    let mut out = [0u8; 4];
    let mut n = 0u32;
    for (i, seg) in s.split('.').enumerate() {
        if i >= 4 {
            return Err(IpError::BadSegments);
        }
        if seg.is_empty() || !seg.bytes().all(|b| b.is_ascii_digit()) {
            return Err(IpError::NotNumeric);
        }
        // 避免 as_str().parse 的宽松行为，手动累加保证只接受 ASCII 数字
        let mut v: u32 = 0;
        for b in seg.bytes() {
            v = v * 10 + (b - b'0') as u32;
            if v > 255 {
                return Err(IpError::OutOfRange);
            }
        }
        out[i] = v as u8;
        n += 1;
    }
    if n != 4 {
        return Err(IpError::BadSegments);
    }
    Ok(out)
}

/// 内网 / 回环地址判定，对应 Python：
/// `first in (10,127)` 或 `172.16..31` 或 `192.168`。
pub fn is_private_or_loopback(ip: [u8; 4]) -> bool {
    matches!(ip[0], 10 | 127)
        || (ip[0] == 172 && (16..=31).contains(&ip[1]))
        || (ip[0] == 192 && ip[1] == 168)
}

// ---------------------------------------------------------------------------
// 纯逻辑：在内存缓冲上打补丁（与文件系统无关，方便单测）
// ---------------------------------------------------------------------------

#[repr(i32)]
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PatchError {
    /// 文件过小，不是目标
    TooSmall = 20,
    /// 守卫点或指令签名不匹配（版本不符），未做任何修改
    VersionMismatch = 21,
}

#[inline]
fn is_mov_imm(b: &[u8]) -> bool {
    // Python: len==6 && b[0]==0xB8 && b[5]==0x90
    b.len() == 6 && b[0] == 0xB8 && b[5] == 0x90
}

/// A 点补丁：B8 <ip4> 90（mov eax, 0x90?????? + nop）
#[inline]
fn patch_a_bytes(ip: [u8; 4]) -> [u8; 6] {
    [0xB8, ip[0], ip[1], ip[2], ip[3], 0x90]
}

/// 在已读入的字节缓冲上执行校验 + 改写，返回是否实际发生改动。
/// 幂等：已打过补丁（任意 IP）也能再次处理。
pub fn repair_bytes(data: &mut [u8], ip: [u8; 4]) -> Result<bool, PatchError> {
    let off_a = dec_u32(&E_OFF_A);
    let off_b = dec_u32(&E_OFF_B);
    let guards = [dec_u32(&E_GUARD_0), dec_u32(&E_GUARD_1)];
    let orig_a = dec(&E_ORIG_A);
    let orig_b = dec(&E_ORIG_B);
    let guard2 = dec(&E_GUARD2);
    let nop6 = dec(&E_NOP6);

    let need = [off_a, off_b, guards[0], guards[1]].into_iter().max().unwrap() + 6;
    if data.len() < need {
        return Err(PatchError::TooSmall);
    }

    // bind/listen 守卫：两个点都必须是 FF 15
    for &g in &guards {
        if data[g..g + 2] != guard2 {
            return Err(PatchError::VersionMismatch);
        }
    }

    let cur_a: [u8; 6] = data[off_a..off_a + 6].try_into().unwrap();
    let cur_b: [u8; 6] = data[off_b..off_b + 6].try_into().unwrap();

    let patch_a = patch_a_bytes(ip);

    // A 点：原始指令 / 已是目标补丁 / 任意 mov imm(可改 IP) 三者之一才放行
    let a_ok = cur_a == orig_a || cur_a == patch_a || is_mov_imm(&cur_a);
    // B 点：原始指令或已 NOP
    let b_ok = cur_b == orig_b || cur_b == nop6;
    if !a_ok || !b_ok {
        return Err(PatchError::VersionMismatch);
    }

    let mut changed = false;
    if cur_a != patch_a {
        data[off_a..off_a + 6].copy_from_slice(&patch_a);
        changed = true;
    }
    if cur_b != nop6 {
        data[off_b..off_b + 6].copy_from_slice(&nop6);
        changed = true;
    }
    Ok(changed)
}

// ---------------------------------------------------------------------------
// 文件级流程：读取 -> 校验 -> 补丁 -> 原子另存（不动原文件）
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RepairError {
    EmptyPath,
    NotFound,
    NotExe,
    ReadFailed,
    WriteFailed,
    /// 运行环境自检未通过（反调试/反篡改命中）。对外表现为普通失败，不暴露原因。
    EnvReject,
    Ip(IpError),
    Patch(PatchError),
}

impl RepairError {
    /// 稳定的跨语言错误码（FFI 使用）
    pub fn code(self) -> i32 {
        match self {
            RepairError::EmptyPath => 1,
            RepairError::NotFound => 2,
            RepairError::NotExe => 3,
            RepairError::ReadFailed => 4,
            RepairError::WriteFailed => 5,
            RepairError::EnvReject => 6,
            RepairError::Ip(e) => e as i32,
            RepairError::Patch(e) => e as i32,
        }
    }
}

impl From<IpError> for RepairError {
    fn from(e: IpError) -> Self {
        RepairError::Ip(e)
    }
}
impl From<PatchError> for RepairError {
    fn from(e: PatchError) -> Self {
        RepairError::Patch(e)
    }
}

#[derive(Debug, Clone)]
pub struct RepairResult {
    /// 生成文件的完整路径
    pub out_path: PathBuf,
    /// 规范化后的点分 IP
    pub ip_clean: String,
    /// 输入 IP 是否为内网/回环（上层据此给警告）
    pub is_private: bool,
}

/// 对应 Python make_repair 的文件流程部分。
pub fn make_repair(src_exe: &str, ip_str: &str) -> Result<RepairResult, RepairError> {
    // 路径规整：strip + 去引号（等价 Python strip().strip('"')）
    let raw = src_exe.trim().trim_matches('"');
    if raw.is_empty() {
        return Err(RepairError::EmptyPath);
    }
    let src = Path::new(raw);
    if !src.is_file() {
        return Err(RepairError::NotFound);
    }
    let exe_ext = dec_str(&E_EXE);
    let is_exe = src
        .file_name()
        .and_then(|n| n.to_str())
        .map(|n| n.to_ascii_lowercase().ends_with(exe_ext.as_str()))
        .unwrap_or(false);
    if !is_exe {
        return Err(RepairError::NotExe);
    }

    // IP（先于文件内容处理，与 Python 顺序一致）
    let ip = ip_clean(ip_str)?;
    let is_private = is_private_or_loopback(ip);

    // 输出路径：同目录、同文件名 + 混淆后缀
    let dir = src.parent().unwrap_or_else(|| Path::new(""));
    let stem = src
        .file_stem()
        .and_then(|s| s.to_str())
        .unwrap_or_default();
    let suffix = dec_str(&E_SUFFIX);
    let mut out_name = String::with_capacity(stem.len() + suffix.len() + 4);
    out_name.push_str(stem);
    out_name.push_str(&suffix);
    out_name.push_str(&exe_ext);
    let out_path = dir.join(out_name);

    let mut data = fs::read(src).map_err(|_| RepairError::ReadFailed)?;
    repair_bytes(&mut data, ip)?;

    // 第 3 道：校验完成、写盘前再检一次；若中途被附加，宁可不产出。
    if guard::is_unsafe_env() {
        return Err(RepairError::EnvReject);
    }

    // 临时文件 + rename，模拟 Python os.replace 的原子落盘（Windows 上 rename 会覆盖）
    let tmp = out_path.with_extension("exe.tmp");
    fs::write(&tmp, &data).map_err(|_| RepairError::WriteFailed)?;
    fs::rename(&tmp, &out_path).map_err(|_| RepairError::WriteFailed)?;

    Ok(RepairResult {
        out_path,
        ip_clean: format!("{}.{}.{}.{}", ip[0], ip[1], ip[2], ip[3]),
        is_private,
    })
}

// ===========================================================================
// C ABI：供现有 Python(tkinter) UI 通过 ctypes 调用，也可被 C/C++/其他语言链接
// 约定：调用方分配缓冲；本库不向调用方传递需要释放的堆内存。
// ===========================================================================

#[repr(C)]
pub struct CEosResult {
    /// 0=成功；其余见 RepairError/IpError/PatchError 的 i32 值
    pub code: c_int,
    /// 成功=1 表示内网/回环(建议上层警告)；失败=0
    pub warn_private: c_int,
    /// 规范化 IP（NUL 结尾，不足置 0）
    pub ip: [u8; 16],
    /// 输出文件路径（UTF-8，NUL 结尾）
    pub out_path: [u8; 1024],
}

fn write_into(buf: &mut [u8], s: &str) {
    let b = s.as_bytes();
    let n = b.len().min(buf.len() - 1);
    buf[..n].copy_from_slice(&b[..n]);
    buf[n] = 0;
}

/// FFI 入口（导出名刻意无语义）：`int ec_run(const char*, const char*, CEosResult*)`。
/// 路径按 UTF-8 传入（Python 侧用路径的 UTF-8 编码）。
///
/// # Safety
/// `exe` / `ip` 必须是以 NUL 结尾的 UTF-8 字符串，`out` 必须指向有效 CEosResult。
#[no_mangle]
pub unsafe extern "C" fn ec_run(
    exe: *const c_char,
    ip: *const c_char,
    out: *mut CEosResult,
) -> c_int {
    // 第 1 道：入口即自检（PEB / NtQuery / 远程调试器，可选时序）
    if guard::is_unsafe_env() {
        return RepairError::EnvReject.code();
    }
    if exe.is_null() || ip.is_null() || out.is_null() {
        return RepairError::EmptyPath.code();
    }
    let r = &mut *out;
    r.ip = [0u8; 16];
    r.out_path = [0u8; 1024];
    r.warn_private = 0;

    let cstr = |p: *const c_char| -> String {
        std::ffi::CStr::from_ptr(p).to_string_lossy().into_owned()
    };
    let exe_s = cstr(exe);
    let ip_s = cstr(ip);

    // 第 2 道：参数解析后、触碰文件前再检一次，避免入口被一次性 patch 掉。
    if guard::is_unsafe_env() {
        return RepairError::EnvReject.code();
    }

    match make_repair(&exe_s, &ip_s) {
        Ok(res) => {
            r.code = 0;
            r.warn_private = res.is_private as c_int;
            write_into(&mut r.ip, &res.ip_clean);
            write_into(&mut r.out_path, &res.out_path.to_string_lossy());
            0
        }
        Err(e) => e.code(),
    }
}

// ===========================================================================
// 单元测试：与 Python 实现逐条等价
// ===========================================================================

#[cfg(test)]
mod tests {
    use super::*;

    const OFF_A: usize = 0x00AD6ECE;
    const OFF_B: usize = 0x00AD6F55;
    const G0: usize = 0x00AD6568;
    const G1: usize = 0x00AD65B9;

    fn valid_fixture() -> Vec<u8> {
        let mut d = vec![0u8; OFF_B + 64];
        d[G0..G0 + 2].copy_from_slice(&[0xFF, 0x15]);
        d[G1..G1 + 2].copy_from_slice(&[0xFF, 0x15]);
        d[OFF_A..OFF_A + 6].copy_from_slice(&[0xFF, 0x15, 0x9C, 0xBD, 0x52, 0x00]);
        d[OFF_B..OFF_B + 6].copy_from_slice(&[0x8B, 0x41, 0x04, 0x89, 0x47, 0x04]);
        d
    }

    #[test]
    fn consts_decode_correctly() {
        assert_eq!(dec_u32(&E_OFF_A), OFF_A);
        assert_eq!(dec_u32(&E_OFF_B), OFF_B);
        assert_eq!(dec(&E_ORIG_A), [0xFF, 0x15, 0x9C, 0xBD, 0x52, 0x00]);
        assert_eq!(dec(&E_ORIG_B), [0x8B, 0x41, 0x04, 0x89, 0x47, 0x04]);
        assert_eq!(dec_str(&E_SUFFIX), "_repair");
        assert_eq!(dec_str(&E_EXE), ".exe");
    }

    #[test]
    fn ip_good() {
        assert_eq!(ip_clean("101.42.168.230").unwrap(), [101, 42, 168, 230]);
        assert_eq!(ip_clean("  0.0.0.0 ").unwrap(), [0, 0, 0, 0]);
        assert_eq!(ip_clean("255.255.255.255").unwrap(), [255; 4]);
    }

    #[test]
    fn ip_bad() {
        assert_eq!(ip_clean("1.2.3"), Err(IpError::BadSegments));
        assert_eq!(ip_clean("1.2.3.4.5"), Err(IpError::BadSegments));
        assert_eq!(ip_clean("1.a.3.4"), Err(IpError::NotNumeric));
        assert_eq!(ip_clean("1..3.4"), Err(IpError::NotNumeric));
        assert_eq!(ip_clean("1. 2.3.4"), Err(IpError::NotNumeric));
        assert_eq!(ip_clean("256.0.0.0"), Err(IpError::OutOfRange));
        assert_eq!(ip_clean("999.0.0.0"), Err(IpError::OutOfRange));
        // Python isdigit 会接受某些 Unicode 数字；业务上应拒绝非 ASCII
        assert_eq!(ip_clean("1.2.3.\u{00B2}"), Err(IpError::NotNumeric));
    }

    #[test]
    fn private_detection() {
        let cases = [
            ("10.0.0.1", true),
            ("127.0.0.1", true),
            ("172.16.0.1", true),
            ("172.31.255.255", true),
            ("172.15.0.1", false),
            ("172.32.0.1", false),
            ("192.168.1.1", true),
            ("192.169.1.1", false),
            ("101.42.168.230", false),
            ("0.0.0.0", false),
        ];
        for (s, want) in cases {
            assert_eq!(is_private_or_loopback(ip_clean(s).unwrap()), want, "{}", s);
        }
    }

    #[test]
    fn patch_happy_path() {
        let mut d = valid_fixture();
        assert!(repair_bytes(&mut d, [101, 42, 168, 230]).unwrap());
        assert_eq!(d[OFF_A..OFF_A + 6], [0xB8, 101, 42, 168, 230, 0x90]);
        assert_eq!(d[OFF_B..OFF_B + 6], [0x90; 6]);
    }

    #[test]
    fn patch_idempotent_same_ip() {
        let mut d = valid_fixture();
        assert!(repair_bytes(&mut d, [1, 2, 3, 4]).unwrap());
        // 再来一遍相同 IP：无改动但成功
        assert!(!repair_bytes(&mut d, [1, 2, 3, 4]).unwrap());
    }

    #[test]
    fn patch_re_patch_different_ip() {
        let mut d = valid_fixture();
        repair_bytes(&mut d, [1, 1, 1, 1]).unwrap();
        // 已打补丁为 mov imm，允许换 IP
        assert!(repair_bytes(&mut d, [8, 8, 8, 8]).unwrap());
        assert_eq!(d[OFF_A..OFF_A + 6], [0xB8, 8, 8, 8, 8, 0x90]);
    }

    #[test]
    fn patch_guard_fail() {
        let mut d = valid_fixture();
        d[G0] = 0x00; // 破坏守卫
        assert_eq!(repair_bytes(&mut d, [1, 2, 3, 4]), Err(PatchError::VersionMismatch));
        // 必须未做任何修改
        assert_eq!(d[OFF_A..OFF_A + 6], [0xFF, 0x15, 0x9C, 0xBD, 0x52, 0x00]);
    }

    #[test]
    fn patch_sig_a_fail() {
        let mut d = valid_fixture();
        d[OFF_A] = 0x00;
        assert_eq!(repair_bytes(&mut d, [1, 2, 3, 4]), Err(PatchError::VersionMismatch));
    }

    #[test]
    fn patch_too_small() {
        let mut d = vec![0u8; 16];
        assert_eq!(repair_bytes(&mut d, [1, 2, 3, 4]), Err(PatchError::TooSmall));
    }
}
