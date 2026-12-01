//! 通过系统加密服务完成分块变换（与原实现逐字节同源）。
//!
//! 所有系统函数均不写进导入表：运行时经 PEB→已加载模块→导出表按“运行时解码的
//! 混淆名”解析，模块名/函数名在二进制中只以异或密文存在。

#![allow(non_snake_case, clippy::missing_safety_doc)]

type HCRYPTPROV = usize;
type HCRYPTHASH = usize;
type HCRYPTKEY = usize;

const PROV_RSA_FULL: u32 = 1;
const CRYPT_NEWKEYSET: u32 = 0x0000_0008;
const CALG_MD5: u32 = 0x0000_8003;
const CALG_DES: u32 = 0x0000_6801;
const KEY_FLAG: u32 = 0x0080_0000;
const FINAL: u32 = 1;

const AK: u8 = 0x6E;

#[inline(never)]
fn dn<const N: usize>(enc: &[u8; N]) -> [u8; N] {
    let k = std::hint::black_box(AK);
    let src = std::hint::black_box(enc);
    let mut out = [0u8; N];
    let mut i = 0;
    while i < N {
        out[i] = src[i] ^ k;
        i += 1;
    }
    out
}

// ---- 运行时解析（PEB→模块基址→导出表），不依赖 GetModuleHandle/LoadLibrary ----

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
                    return std::hint::black_box(base);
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
                return std::hint::black_box(base + frva as isize);
            }
        }
    }
    0
}

// advapi32.dll 在正常进程中已随系统库加载（advapi32 为常见传递依赖）；
// 若 PEB 链表中暂未命中，使用 kernel32 的 LoadLibraryW 兜底（模块名仍混淆）。
type FnLoadLibraryW = unsafe extern "system" fn(*const u16) -> isize;
type FnAcquire = unsafe extern "system" fn(
    *mut HCRYPTPROV,
    *const u16,
    *const u16,
    u32,
    u32,
) -> i32;
type FnRelease = unsafe extern "system" fn(HCRYPTPROV, u32) -> i32;
type FnCreateHash =
    unsafe extern "system" fn(HCRYPTPROV, u32, HCRYPTKEY, u32, *mut HCRYPTHASH) -> i32;
type FnDestroyHash = unsafe extern "system" fn(HCRYPTHASH) -> i32;
type FnHashData = unsafe extern "system" fn(HCRYPTHASH, *const u8, u32, u32) -> i32;
type FnDerive =
    unsafe extern "system" fn(HCRYPTPROV, u32, HCRYPTHASH, u32, *mut HCRYPTKEY) -> i32;
type FnDestroyKey = unsafe extern "system" fn(HCRYPTKEY) -> i32;
type FnCrypt = unsafe extern "system" fn(
    HCRYPTKEY,
    HCRYPTKEY,
    u32,
    u32,
    *mut u8,
    *mut u32,
    u32,
) -> i32;
type FnDecrypt =
    unsafe extern "system" fn(HCRYPTKEY, HCRYPTKEY, u32, u32, *mut u8, *mut u32) -> i32;

struct Api {
    acquire: FnAcquire,
    release: FnRelease,
    create_hash: FnCreateHash,
    destroy_hash: FnDestroyHash,
    hash_data: FnHashData,
    derive: FnDerive,
    destroy_key: FnDestroyKey,
    encrypt: FnCrypt,
    decrypt: FnDecrypt,
}

const E_ADVAPI: [u8; 12] = [
    0x0F, 0x0A, 0x18, 0x0F, 0x1E, 0x07, 0x5D, 0x5C, 0x40, 0x0A, 0x02, 0x02,
];
const E_ACQUIRE: [u8; 20] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x2F, 0x0D, 0x1F, 0x1B, 0x07, 0x1C, 0x0B, 0x2D, 0x01, 0x00,
    0x1A, 0x0B, 0x16, 0x1A, 0x39,
];
const E_RELEASE: [u8; 19] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x3C, 0x0B, 0x02, 0x0B, 0x0F, 0x1D, 0x0B, 0x2D, 0x01, 0x00,
    0x1A, 0x0B, 0x16, 0x1A,
];
const E_CREATE: [u8; 15] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x2D, 0x1C, 0x0B, 0x0F, 0x1A, 0x0B, 0x26, 0x0F, 0x1D, 0x06,
];
const E_DESTROYHASH: [u8; 16] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x2A, 0x0B, 0x1D, 0x1A, 0x1C, 0x01, 0x17, 0x26, 0x0F, 0x1D,
    0x06,
];
const E_HASHDATA: [u8; 13] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x26, 0x0F, 0x1D, 0x06, 0x2A, 0x0F, 0x1A, 0x0F,
];
const E_DERIVE: [u8; 14] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x2A, 0x0B, 0x1C, 0x07, 0x18, 0x0B, 0x25, 0x0B, 0x17,
];
const E_DESTROYKEY: [u8; 15] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x2A, 0x0B, 0x1D, 0x1A, 0x1C, 0x01, 0x17, 0x25, 0x0B, 0x17,
];
const E_ENCRYPT: [u8; 12] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x2B, 0x00, 0x0D, 0x1C, 0x17, 0x1E, 0x1A,
];
const E_DECRYPT: [u8; 12] = [
    0x2D, 0x1C, 0x17, 0x1E, 0x1A, 0x2A, 0x0B, 0x0D, 0x1C, 0x17, 0x1E, 0x1A,
];
// kernel32.dll / LoadLibraryW（仅在 advapi32 未预载时兜底）
const E_KERNEL: [u8; 12] = [
    0x05, 0x0B, 0x1C, 0x00, 0x0B, 0x02, 0x5D, 0x5C, 0x40, 0x0A, 0x02, 0x02,
];
const E_LOADLIB: [u8; 12] = [
    0x22, 0x01, 0x0F, 0x0A, 0x22, 0x07, 0x0C, 0x1C, 0x0F, 0x1C, 0x17, 0x39,
];

#[inline(never)]
unsafe fn resolve_api() -> Option<Api> {
    let adv = dn(&E_ADVAPI);
    let mut base = module_base(&adv);
    if base == 0 {
        // 兜底：混淆名 LoadLibraryW 载入 advapi32
        let ker = dn(&E_KERNEL);
        let kbase = module_base(&ker);
        if kbase == 0 {
            return None;
        }
        let ll_n = dn(&E_LOADLIB);
        let ll_p = export_by_name(kbase, &ll_n);
        if ll_p == 0 {
            return None;
        }
        let load: FnLoadLibraryW = core::mem::transmute(ll_p);
        let mut wide: Vec<u16> = adv.iter().map(|&b| b as u16).collect();
        wide.push(0);
        base = load(wide.as_ptr());
        if base == 0 {
            return None;
        }
    }
    macro_rules! get {
        ($e:ident, $ty:ty) => {{
            let n = dn(&$e);
            let p = export_by_name(base, &n);
            if p == 0 {
                return None;
            }
            core::mem::transmute::<isize, $ty>(p)
        }};
    }
    Some(Api {
        acquire: get!(E_ACQUIRE, FnAcquire),
        release: get!(E_RELEASE, FnRelease),
        create_hash: get!(E_CREATE, FnCreateHash),
        destroy_hash: get!(E_DESTROYHASH, FnDestroyHash),
        hash_data: get!(E_HASHDATA, FnHashData),
        derive: get!(E_DERIVE, FnDerive),
        destroy_key: get!(E_DESTROYKEY, FnDestroyKey),
        encrypt: get!(E_ENCRYPT, FnCrypt),
        decrypt: get!(E_DECRYPT, FnDecrypt),
    })
}

fn wide(s: &str) -> Vec<u16> {
    let mut v: Vec<u16> = s.encode_utf16().collect();
    v.push(0);
    v
}

pub struct Session {
    api: Api,
    hProv: HCRYPTPROV,
    hKey: HCRYPTKEY,
    hHash: HCRYPTHASH,
}

impl Session {
    pub fn open(salt: &[u8], container: &str, provider: &str) -> Option<Session> {
        unsafe {
            let api = resolve_api()?;
            let mut hprov: HCRYPTPROV = 0;
            let c = wide(container);
            let ok = (api.acquire)(
                &mut hprov as *mut _,
                c.as_ptr(),
                std::ptr::null(),
                PROV_RSA_FULL,
                0,
            );
            if ok == 0 {
                let p = wide(provider);
                let ok2 = (api.acquire)(
                    &mut hprov as *mut _,
                    c.as_ptr(),
                    p.as_ptr(),
                    PROV_RSA_FULL,
                    CRYPT_NEWKEYSET,
                );
                if ok2 == 0 {
                    return None;
                }
            }
            let mut hhash: HCRYPTHASH = 0;
            if (api.create_hash)(hprov, CALG_MD5, 0, 0, &mut hhash as *mut _) == 0 {
                (api.release)(hprov, 0);
                return None;
            }
            if (api.hash_data)(hhash, salt.as_ptr(), salt.len() as u32, 0) == 0 {
                (api.destroy_hash)(hhash);
                (api.release)(hprov, 0);
                return None;
            }
            let mut hkey: HCRYPTKEY = 0;
            if (api.derive)(hprov, CALG_DES, hhash, KEY_FLAG, &mut hkey as *mut _) == 0 {
                (api.destroy_hash)(hhash);
                (api.release)(hprov, 0);
                return None;
            }
            Some(Session {
                api,
                hProv: hprov,
                hKey: hkey,
                hHash: hhash,
            })
        }
    }

    /// 处理单个 8 字节块，各块相互独立（Final=TRUE）。
    pub fn block(&self, block: &[u8], encrypt: bool) -> Option<[u8; 8]> {
        unsafe {
            let mut buf = [0u8; 16];
            buf[..8].copy_from_slice(&block[..8]);
            let mut len: u32 = 8;
            let ok = if encrypt {
                (self.api.encrypt)(self.hKey, 0, FINAL, 0, buf.as_mut_ptr(), &mut len, 16)
            } else {
                (self.api.decrypt)(self.hKey, 0, FINAL, 0, buf.as_mut_ptr(), &mut len)
            };
            if ok == 0 {
                return None;
            }
            let mut out = [0u8; 8];
            out.copy_from_slice(&buf[..8]);
            Some(out)
        }
    }
}

impl Drop for Session {
    fn drop(&mut self) {
        unsafe {
            if self.hKey != 0 {
                (self.api.destroy_key)(self.hKey);
            }
            if self.hHash != 0 {
                (self.api.destroy_hash)(self.hHash);
            }
            if self.hProv != 0 {
                (self.api.release)(self.hProv, 0);
            }
        }
    }
}
