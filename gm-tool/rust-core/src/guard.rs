//! guard.rs —— 分层用户态反调试模块模板（x86_64-windows，零外部 crate，feature 开关）
//!
//! 用法：把本文件复制为 crate 的 src/guard.rs，在 lib.rs 顶部 `mod guard;`，
//!       并在 FFI 入口及“写盘/返回结果前”等多个位置调用 guard::is_unsafe_env()。
//!
//! 设计原则（务必遵守，否则要么误伤要么白做）：
//! - 只作为风险信号：命中时由 FFI 层返回一个“看似普通”的中性错误码（见 core_lib 模板 code=6），
//!   不弹窗、不破坏数据、不暴露“检测到调试器”。
//! - 默认 `anti-debug` 开温和项（PEB / NtQueryInformationProcess / CheckRemoteDebuggerPresent）。
//! - `anti-timing`（rdtsc 单步检测）默认不随 anti-debug 开，需要显式 `--features anti-timing`。
//! - 不做反虚拟机：真实用户可能就在云服务器/虚拟机里运行，误伤代价高。
//! - 所有反调试 API/模块名都运行时 XOR 解码；模块基址与导出地址通过“PEB 遍历 +
//!   手解析导出表”取得，因此导入表与 .rdata 都不出现反调试 API 名。
//!
//! 边界：用户态手段可被 ScyllaHide/TitanHide 等 hook ntdll 绕过；价值是挡住“随手附加单步”
//!   的初级逆向，不是绝对防御。

#![allow(clippy::missing_safety_doc)]

#[cfg(all(windows, target_arch = "x86_64", feature = "anti-debug"))]
mod imp {
    use core::ffi::c_void;
    use std::hint::black_box;

    type HANDLE = isize;
    type BOOL = i32;

    // 敏感名（模块/API）运行时 XOR 解码的 key。
    // 生产环境建议改成与业务常量不同的值；密文数组用 scripts/obf_const.py 同算法离线生成。
    const AK: u8 = 0x6E;

    /// 解码到固定 64 字节栈缓冲（调用方按真实长度切片）；足够容纳模块名/API 名。
    /// black_box 阻止编译期把密文折叠回明文。
    #[inline(never)]
    fn dn<const N: usize>(enc: &[u8; N]) -> [u8; 64] {
        debug_assert!(N < 64);
        let k = black_box(AK);
        let src = black_box(enc);
        let mut out = [0u8; 64];
        let mut i = 0;
        while i < N {
            out[i] = src[i] ^ k;
            i += 1;
        }
        out
    }

    #[inline(never)]
    unsafe fn peb() -> *const u8 {
        let p: *const u8;
        core::arch::asm!("mov {}, gs:[0x60]", out(reg) p, options(nostack, readonly));
        p
    }

    // 遍历 PEB->Ldr InLoadOrderModuleList，按（小写）名字找已加载模块基址。
    // LDR_DATA_TABLE_ENTRY(InLoadOrder): FLINK@0x00, DllBase@0x30,
    //   BaseDllName UNICODE_STRING: Length@0x58, Buffer@0x60。
    #[inline(never)]
    unsafe fn module_base(name_lower: &[u8]) -> isize {
        let peb = peb();
        let ldr = *(peb.add(0x18) as *const *const u8);
        if ldr.is_null() {
            return 0;
        }
        let head = ldr.add(0x10) as *const isize;
        let first = *head;
        let mut cur = first;
        while cur != 0 && cur != head as isize {
            let base = *(cur as *const isize).add(0x30 / 8);
            if base != 0 {
                let len = *(cur as *const u16).add(0x58 / 2) as usize;
                let buf = *(cur as *const *const u16).add(0x60 / 8);
                if !buf.is_null() && len / 2 >= name_lower.len() {
                    let mut m = true;
                    for i in 0..name_lower.len() {
                        let c = (*buf.add(i)) as u8;
                        if c.to_ascii_lowercase() != name_lower[i] {
                            m = false;
                            break;
                        }
                    }
                    if m {
                        return black_box(base);
                    }
                }
            }
            cur = *(cur as *const isize);
        }
        0
    }

    // 在已加载模块基址上手动解析 PE 导出表，按名字取函数地址（不依赖 GetProcAddress）。
    #[inline(never)]
    unsafe fn export_by_name(base: isize, want: &[u8]) -> isize {
        let dos = base as *const u8;
        let e_lfanew = *(dos.add(0x3C) as *const i32) as usize;
        let nt = dos.add(e_lfanew);
        // IMAGE_NT_HEADERS64: OptionalHeader@0x18；DataDirectory[0]=Export @ +0x70
        let exp_rva = *(nt.add(0x18 + 0x70) as *const u32) as usize;
        let exp_size = *(nt.add(0x18 + 0x74) as *const u32) as usize;
        if exp_rva == 0 || exp_size == 0 {
            return 0;
        }
        let exp = dos.add(exp_rva);
        let n_names = *(exp.add(0x18) as *const u32) as usize;
        let funcs_rva = *(exp.add(0x1C) as *const u32) as usize;
        let names_rva = *(exp.add(0x20) as *const u32) as usize;
        let ord_rva = *(exp.add(0x24) as *const u32) as usize;
        let names = dos.add(names_rva) as *const u32;
        let ords = dos.add(ord_rva) as *const u16;
        let funcs = dos.add(funcs_rva) as *const u32;
        for i in 0..n_names {
            let np = dos.add(*names.add(i) as usize);
            let mut eq = true;
            for j in 0..want.len() {
                if *np.add(j) != want[j] {
                    eq = false;
                    break;
                }
            }
            if eq && *np.add(want.len()) == 0 {
                let ord = *ords.add(i) as usize;
                let frva = *funcs.add(ord) as usize;
                if frva != 0 {
                    return black_box(base + frva as isize);
                }
            }
        }
        0
    }

    // ---- 检测 1：PEB.BeingDebugged(+0x02) 与 NtGlobalFlag(+0xBC) 调试堆组合 ----
    #[inline(never)]
    unsafe fn peb_flags() -> bool {
        let peb = peb();
        let being = *peb.add(0x02);
        let global_flags = *(peb.add(0xBC) as *const u32);
        const DEBUG_HEAP: u32 = 0x70; // FLG_HEAP_ENABLE_TAIL|FREE|VALIDATE_PARAMETERS
        black_box(being) != 0 || (black_box(global_flags) & DEBUG_HEAP) == DEBUG_HEAP
    }

    type FnNtQuery =
        unsafe extern "system" fn(HANDLE, u32, *mut c_void, u32, *mut u32) -> i32;

    // ---- 检测 2：动态解析 ntdll!NtQueryInformationProcess ----
    //   ProcessDebugPort=7（非0即被调试）/ ProcessDebugFlags=0x1F（NoDebugInherit 被调试为0）
    //   / ProcessDebugObjectHandle=0x1E（调用成功即存在调试对象）
    #[inline(never)]
    unsafe fn nt_query_check() -> bool {
        // 以下 4 个密文以 key=0x6E 离线生成（示例值，可用 scripts/obf_const.py 复算/替换）：
        //   ntdll.dll                  (9)
        //   NtQueryInformationProcess  (25)
        const E_NTDLL: [u8; 9] =
            [0x00, 0x1A, 0x0A, 0x02, 0x02, 0x40, 0x0A, 0x02, 0x02];
        const E_NTQIP: [u8; 25] = [
            0x20, 0x1A, 0x3F, 0x1B, 0x0B, 0x1C, 0x17, 0x27, 0x00, 0x08, 0x01, 0x1C, 0x03, 0x0F,
            0x1A, 0x07, 0x01, 0x00, 0x3E, 0x1C, 0x01, 0x0D, 0x0B, 0x1D, 0x1D,
        ];
        let n = dn(&E_NTDLL);
        let ntdll = module_base(&n[..9]);
        if ntdll == 0 {
            return false;
        }
        let a = dn(&E_NTQIP);
        let addr = export_by_name(ntdll, &a[..25]);
        if addr == 0 {
            return false; // 解析失败不误伤
        }
        let f: FnNtQuery = core::mem::transmute(addr);
        let me = -1isize; // GetCurrentProcess 伪句柄
        let mut detected = false;
        let mut ret = 0u32;

        let mut port: usize = 0;
        if f(
            me,
            7,
            &mut port as *mut _ as *mut _,
            core::mem::size_of::<usize>() as u32,
            &mut ret,
        ) == 0
        {
            detected |= port != 0;
        }

        let mut flags: u32 = 1; // 正常=1，被调试=0
        if f(me, 0x1F, &mut flags as *mut _ as *mut _, 4, &mut ret) == 0 {
            detected |= flags == 0;
        }

        let mut hobj: isize = 0;
        if f(
            me,
            0x1E,
            &mut hobj as *mut _ as *mut _,
            core::mem::size_of::<isize>() as u32,
            &mut ret,
        ) == 0
        {
            detected |= true;
        }
        black_box(detected)
    }

    type FnCheckRemote = unsafe extern "system" fn(HANDLE, *mut BOOL) -> i32;

    // key=0x6E：kernel32.dll(12) / CheckRemoteDebuggerPresent(26)
    const E_K32: [u8; 12] =
        [0x05, 0x0B, 0x1C, 0x00, 0x0B, 0x02, 0x5D, 0x5C, 0x40, 0x0A, 0x02, 0x02];
    const E_CRDP: [u8; 26] = [
        0x2D, 0x06, 0x0B, 0x0D, 0x05, 0x3C, 0x0B, 0x03, 0x01, 0x1A, 0x0B, 0x2A, 0x0B, 0x0C,
        0x1B, 0x09, 0x09, 0x0B, 0x1C, 0x3E, 0x1C, 0x0B, 0x1D, 0x0B, 0x00, 0x1A,
    ];
    const E_LOAD: [u8; 12] =
        [0x22, 0x01, 0x0F, 0x0A, 0x22, 0x07, 0x0C, 0x1C, 0x0F, 0x1C, 0x17, 0x39];
    const E_BC_DLL: [u8; 10] =
        [0x0C, 0x0D, 0x1C, 0x17, 0x1E, 0x1A, 0x40, 0x0A, 0x02, 0x02];
    const E_BC_GEN: [u8; 15] =
        [0x2C, 0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x29, 0x0B, 0x00, 0x3C, 0x0F, 0x00, 0x0A, 0x01, 0x03];
    const E_ADV: [u8; 12] =
        [0x0F, 0x0A, 0x18, 0x0F, 0x1E, 0x07, 0x5D, 0x5C, 0x40, 0x0A, 0x02, 0x02];
    const E_RTL: [u8; 17] =
        [0x3D, 0x17, 0x1D, 0x1A, 0x0B, 0x03, 0x28, 0x1B, 0x00, 0x0D, 0x1A, 0x07, 0x01, 0x00, 0x5E, 0x5D, 0x58];

    // ---- 检测 3：动态解析 kernel32!CheckRemoteDebuggerPresent(GetCurrentProcess,&b) ----
    #[inline(never)]
    unsafe fn remote_check() -> bool {
        let k = dn(&E_K32);
        let k32 = module_base(&k[..12]);
        if k32 == 0 {
            return false;
        }
        let a = dn(&E_CRDP);
        let addr = export_by_name(k32, &a[..26]);
        if addr == 0 {
            return false;
        }
        let f: FnCheckRemote = core::mem::transmute(addr);
        let mut present: BOOL = 0;
        if f(-1isize, &mut present) != 0 {
            black_box(present) != 0
        } else {
            false
        }
    }

    type FnLoadW = unsafe extern "system" fn(*const u16) -> isize;
    type FnBCrypt = unsafe extern "system" fn(isize, *mut u8, u32, u32) -> i32;
    type FnRtl = unsafe extern "system" fn(*mut u8, u32) -> i32;

    // ---- 安全随机：LoadLibraryW 动态载入 bcrypt/advapi32 + 手解析导出，避免静态导入 ----
    #[inline(never)]
    pub fn secure_fill(buf: &mut [u8]) -> bool {
        unsafe {
            let k32 = module_base(&dn(&E_K32)[..12]);
            if k32 == 0 {
                return false;
            }
            let ln = dn(&E_LOAD);
            let load_addr = export_by_name(k32, &ln[..12]);
            if load_addr == 0 {
                return false;
            }
            let load: FnLoadW = core::mem::transmute(load_addr);

            let wide = |s: &[u8]| -> Vec<u16> {
                s.iter().map(|&c| c as u16).chain(core::iter::once(0)).collect()
            };

            // 优先 BCryptGenRandom(NULL, buf, len, BCRYPT_USE_SYSTEM_PREFERRED_RNG=2)
            let bd = dn(&E_BC_DLL);
            let bg = dn(&E_BC_GEN);
            let bdll = load(wide(&bd[..10]).as_ptr());
            if bdll != 0 {
                if let Some(addr) = core::num::NonZeroIsize::new(export_by_name(bdll, &bg[..15]))
                {
                    let f: FnBCrypt = core::mem::transmute(addr.get());
                    if f(0, buf.as_mut_ptr(), buf.len() as u32, 2) == 0 {
                        return black_box(true);
                    }
                }
            }

            // 回退 advapi32!SystemFunction036(RtlGenRandom)
            let ad = dn(&E_ADV);
            let rt = dn(&E_RTL);
            let adv = load(wide(&ad[..12]).as_ptr());
            if adv != 0 {
                if let Some(addr) = core::num::NonZeroIsize::new(export_by_name(adv, &rt[..17]))
                {
                    let f: FnRtl = core::mem::transmute(addr.get());
                    if f(buf.as_mut_ptr(), buf.len() as u32) != 0 {
                        return black_box(true);
                    }
                }
            }
            false
        }
    }

    /// 温和项综合判定：任一命中即视为风险环境。
    #[inline(never)]
    pub fn detected() -> bool {
        unsafe { black_box(peb_flags() || nt_query_check() || remote_check()) }
    }

    // ---- 检测 4（feature=anti-timing）：rdtsc 包裹确定性计算，单步会放大周期数 ----
    // 阈值刻意放宽（快机器该循环仅数千周期，单步到数十万级），避免慢机器/高负载误伤。
    #[cfg(feature = "anti-timing")]
    #[inline(never)]
    pub fn timing_anomaly() -> bool {
        unsafe {
            let t0: u64;
            let t1: u64;
            core::arch::asm!("rdtsc", out("rax") t0, lateout("rdx") _, options(nostack));
            let mut acc = black_box(0u64);
            for i in 0..2000u64 {
                acc = acc.wrapping_add(i.wrapping_mul(2654435761).rotate_left((i % 32) as u32));
            }
            core::arch::asm!("rdtsc", out("rax") t1, lateout("rdx") _, options(nostack));
            if acc == 0xDEAD_BEEF {
                black_box(acc);
            }
            t1.saturating_sub(t0) > 5_000_000
        }
    }
}

#[cfg(all(windows, target_arch = "x86_64", feature = "anti-debug"))]
#[inline(never)]
pub fn secure_fill(buf: &mut [u8]) -> bool {
    imp::secure_fill(buf)
}

#[cfg(all(windows, target_arch = "x86_64", feature = "anti-debug"))]
#[inline(never)]
pub fn is_unsafe_env() -> bool {
    let d = imp::detected();
    #[cfg(feature = "anti-timing")]
    {
        d || imp::timing_anomaly()
    }
    #[cfg(not(feature = "anti-timing"))]
    {
        d
    }
}

// 未启用（非 Windows / 测试 / --no-default-features）时恒为安全，保证功能与单测不受影响。
#[cfg(not(all(windows, target_arch = "x86_64", feature = "anti-debug")))]
#[inline(never)]
pub fn is_unsafe_env() -> bool {
    false
}

#[cfg(not(all(windows, target_arch = "x86_64", feature = "anti-debug")))]
#[inline(never)]
pub fn secure_fill(_buf: &mut [u8]) -> bool {
    false
}
