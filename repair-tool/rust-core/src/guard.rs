//! 分层反调试 / 反篡改（仅 x86_64-windows，全部走 feature 开关，零外部 crate 依赖）。
//!
//! 设计原则：
//! - 只作为风险信号：检测到调试时由 FFI 层返回一个“看似普通”的失败码，不弹窗、不破坏数据。
//! - 默认 `anti-debug` 开启温和项（PEB / NtQueryInformationProcess / 远程调试器检测），误伤概率低。
//! - 时序检测 `anti-timing` 默认不随 anti-debug 打开，阈值放宽，仅在需要时启用。
//! - 不做反虚拟机：真实用户可能在云服务器 / 虚拟机内运行，误伤代价高。
//! - 全部 Win32/ntdll API 通过“PEB 遍历模块 + 手动解析导出表”动态取得，
//!   导入表与 .rdata 中不出现任何反调试 API 名，隐藏反调试意图。
//!
//! 注意：用户态手段可被 ScyllaHide/TitanHide 等插件绕过；目标是把“随手附加单步”
//! 抬高为“需要先懂绕过反调试”，足以劝退初级逆向。

#[cfg(all(windows, target_arch = "x86_64", feature = "anti-debug"))]
mod imp {
    use core::ffi::c_void;
    use std::hint::black_box;

    type HANDLE = isize;
    type BOOL = i32;

    // ---------------------------------------------------------------------
    // 敏感名（API/模块）运行时 XOR 解码，避免在 .rdata 留下
    // “NtQueryInformationProcess / CheckRemoteDebuggerPresent”等明文。
    // 密文用 scripts/obf_const.py 同算法生成；这里用 const fn 在编译期生成密文，
    // 运行时解到栈上，不污染静态区。
    // ---------------------------------------------------------------------
    const AK: u8 = 0x6E;

    /// 解码到固定 64 字节栈缓冲（调用方按真实长度切片）；足以容纳模块名/API 名。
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

    // ---------------------------------------------------------------------
    // 直接通过 GS 段取 PEB
    // ---------------------------------------------------------------------
    #[inline(never)]
    unsafe fn peb() -> *const u8 {
        let p: *const u8;
        core::arch::asm!("mov {}, gs:[0x60]", out(reg) p, options(nostack, readonly));
        p
    }

    // ---------------------------------------------------------------------
    // 手动遍历 PEB->Ldr 已加载模块，按名字取基址；并手动解析其导出表。
    // 不依赖 GetModuleHandle / GetProcAddress，因此导入表无敏感项。
    // ---------------------------------------------------------------------
    #[inline(never)]
    unsafe fn module_base(name_lower: &[u8]) -> isize {
        let peb = peb();
        let ldr = *(peb.add(0x18) as *const *const u8); // PEB->Ldr
        if ldr.is_null() {
            return 0;
        }
        let head = ldr.add(0x10) as *const isize; // InLoadOrderModuleList
        let first = *head;
        let mut cur = first;
        while cur != 0 && cur != head as isize {
            // LDR_DATA_TABLE_ENTRY(InLoadOrder): InLoadOrderLinks@0x00(FLINK)
            //   DllBase@0x30, BaseDllName(UNICODE_STRING) Length@0x58 Buffer@0x60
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
            cur = *(cur as *const isize); // FLINK
        }
        0
    }

    #[inline(never)]
    unsafe fn export_by_name(base: isize, want: &[u8]) -> isize {
        let dos = base as *const u8;
        let e_lfanew = *(dos.add(0x3C) as *const i32) as usize;
        let nt = dos.add(e_lfanew);
        // IMAGE_NT_HEADERS64: OptionalHeader@0x18；DataDirectory[0]=Export @ OptionalHeader+0x70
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

    // ---------------------------------------------------------------------
    // 检测 1：PEB.BeingDebugged 与 NtGlobalFlag 调试堆组合
    // ---------------------------------------------------------------------
    #[inline(never)]
    unsafe fn peb_flags() -> bool {
        let peb = peb();
        let being = *peb.add(0x02);
        let global_flags = *(peb.add(0xBC) as *const u32);
        const DEBUG_HEAP: u32 = 0x70; // TAIL|FREE|VALIDATE
        black_box(being) != 0 || (black_box(global_flags) & DEBUG_HEAP) == DEBUG_HEAP
    }

    type FnNtQuery =
        unsafe extern "system" fn(HANDLE, u32, *mut c_void, u32, *mut u32) -> i32;

    // ---------------------------------------------------------------------
    // 检测 2：ntdll!NtQueryInformationProcess 动态解析后查
    //   ProcessDebugPort(7) / ProcessDebugFlags(0x1F) / ProcessDebugObjectHandle(0x1E)
    // ---------------------------------------------------------------------
    // 密文常量（key=0x6E，离线生成，静态区只见密文）
    const E_NTDLL: [u8; 9] = [0x00, 0x1A, 0x0A, 0x02, 0x02, 0x40, 0x0A, 0x02, 0x02];
    const E_K32: [u8; 12] = [0x05, 0x0B, 0x1C, 0x00, 0x0B, 0x02, 0x5D, 0x5C, 0x40, 0x0A, 0x02, 0x02];
    const E_NTQIP: [u8; 25] = [
        0x20, 0x1A, 0x3F, 0x1B, 0x0B, 0x1C, 0x17, 0x27, 0x00, 0x08, 0x01, 0x1C, 0x03, 0x0F, 0x1A,
        0x07, 0x01, 0x00, 0x3E, 0x1C, 0x01, 0x0D, 0x0B, 0x1D, 0x1D,
    ];
    const E_CRDP: [u8; 26] = [
        0x2D, 0x06, 0x0B, 0x0D, 0x05, 0x3C, 0x0B, 0x03, 0x01, 0x1A, 0x0B, 0x2A, 0x0B, 0x0C, 0x1B,
        0x09, 0x09, 0x0B, 0x1C, 0x3E, 0x1C, 0x0B, 0x1D, 0x0B, 0x00, 0x1A,
    ];

    #[inline(never)]
    unsafe fn nt_query_check() -> bool {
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

        let mut flags: u32 = 1; // NoDebugInherit：正常=1，被调试=0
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

    // ---------------------------------------------------------------------
    // 检测 3：kernel32!CheckRemoteDebuggerPresent(GetCurrentProcess(), &b)
    // ---------------------------------------------------------------------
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

    /// 温和项综合判定：任一命中即视为风险环境。
    #[inline(never)]
    pub fn detected() -> bool {
        unsafe { black_box(peb_flags() || nt_query_check() || remote_check()) }
    }

    // ---------------------------------------------------------------------
    // 检测 4（可选 feature=anti-timing）：rdtsc 包裹一段确定性计算，
    // 单步会显著放大周期数。阈值刻意放宽，避免在慢机器/高负载下误伤。
    // ---------------------------------------------------------------------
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

// 未启用（非 Windows / 测试 / 显式关闭）时恒为安全，保证功能与单测不受影响。
#[cfg(not(all(windows, target_arch = "x86_64", feature = "anti-debug")))]
#[inline(never)]
pub fn is_unsafe_env() -> bool {
    false
}
