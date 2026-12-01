//! 内部分层自检模块（x86_64-windows，零外部 crate，feature 开关）。

#![allow(clippy::missing_safety_doc)]

#[cfg(all(windows, target_arch = "x86_64", feature = "anti-debug"))]
mod imp {
    use core::ffi::c_void;
    use std::hint::black_box;

    type HANDLE = isize;
    type BOOL = i32;

    const AK: u8 = 0x6E;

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

    #[inline(never)]
    unsafe fn export_by_name(base: isize, want: &[u8]) -> isize {
        let dos = base as *const u8;
        let e_lfanew = *(dos.add(0x3C) as *const i32) as usize;
        let nt = dos.add(e_lfanew);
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

    #[inline(never)]
    unsafe fn peb_flags() -> bool {
        let peb = peb();
        let being = *peb.add(0x02);
        let global_flags = *(peb.add(0xBC) as *const u32);
        const DEBUG_HEAP: u32 = 0x70;
        black_box(being) != 0 || (black_box(global_flags) & DEBUG_HEAP) == DEBUG_HEAP
    }

    type FnNtQuery =
        unsafe extern "system" fn(HANDLE, u32, *mut c_void, u32, *mut u32) -> i32;

    #[inline(never)]
    unsafe fn nt_query_check() -> bool {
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
            return false;
        }
        let f: FnNtQuery = core::mem::transmute(addr);
        let me = -1isize;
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

        let mut flags: u32 = 1;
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

    #[inline(never)]
    unsafe fn remote_check() -> bool {
        const E_K32: [u8; 12] = [
            0x05, 0x0B, 0x1C, 0x00, 0x0B, 0x02, 0x5D, 0x5C, 0x40, 0x0A, 0x02, 0x02,
        ];
        const E_CRDP: [u8; 26] = [
            0x2D, 0x06, 0x0B, 0x0D, 0x05, 0x3C, 0x0B, 0x03, 0x01, 0x1A, 0x0B, 0x2A, 0x0B, 0x0C,
            0x1B, 0x09, 0x09, 0x0B, 0x1C, 0x3E, 0x1C, 0x0B, 0x1D, 0x0B, 0x00, 0x1A,
        ];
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

    #[inline(never)]
    pub fn detected() -> bool {
        unsafe { black_box(peb_flags() || nt_query_check() || remote_check()) }
    }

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

#[cfg(not(all(windows, target_arch = "x86_64", feature = "anti-debug")))]
#[inline(never)]
pub fn is_unsafe_env() -> bool {
    false
}
