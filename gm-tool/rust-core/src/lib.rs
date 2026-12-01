//! eosvc —— 原生机密核心（凭据保管 / 口令摘要 / 安全随机令牌）。
//! 无任何面向用户文案；所有错误以稳定整数码返回。常量运行时 XOR 解码。

#![allow(clippy::needless_range_loop)]

mod guard;

use std::os::raw::{c_char, c_int};

const XK: u8 = 0x5A;

#[inline(never)]
fn dec<const N: usize>(enc: &[u8; N]) -> [u8; N] {
    let key = std::hint::black_box(XK);
    let src = std::hint::black_box(enc);
    let mut out = [0u8; N];
    for i in 0..N {
        out[i] = src[i] ^ key;
    }
    out
}

#[inline(never)]
fn dec_str<const N: usize>(enc: &[u8; N]) -> String {
    String::from_utf8_lossy(&dec(enc)).into_owned()
}

// 离线生成的密文（XOR 0x5A），DLL 中不存在明文凭据。
const E_SQL_USER: [u8; 2] = [0x29, 0x3B];
const E_SQL_PWD: [u8; 11] = [0x3B, 0x33, 0x35, 0x34, 0x39, 0x32, 0x29, 0x74, 0x39, 0x35, 0x37];
const E_MY_USER: [u8; 4] = [0x28, 0x35, 0x35, 0x2E];
const E_MY_PWD: [u8; 11] = [0x3B, 0x33, 0x35, 0x34, 0x39, 0x32, 0x29, 0x74, 0x39, 0x35, 0x37];
const E_SALT: [u8; 13] = [0x1A, 0x79, 0x6F, 0x6C, 0x2B, 0x2E, 0x3B, 0x29, 0x3C, 0x1D, 0x09, 0x1B, 0x1D];
const E_ALPHA: [u8; 62] = [
    0x6A, 0x6B, 0x68, 0x69, 0x6E, 0x6F, 0x6C, 0x6D, 0x62, 0x63, 0x3B, 0x38, 0x39, 0x3E, 0x3F, 0x3C,
    0x3D, 0x32, 0x33, 0x30, 0x31, 0x36, 0x37, 0x34, 0x35, 0x2A, 0x2B, 0x28, 0x29, 0x2E, 0x2F, 0x2C,
    0x2D, 0x22, 0x23, 0x20, 0x1B, 0x18, 0x19, 0x1E, 0x1F, 0x1C, 0x1D, 0x12, 0x13, 0x10, 0x11, 0x16,
    0x17, 0x14, 0x15, 0x0A, 0x0B, 0x08, 0x09, 0x0E, 0x0F, 0x0C, 0x0D, 0x02, 0x03, 0x00,
];

#[repr(i32)]
enum E {
    BadInput = 1,
    RngFailed = 4,
    EnvReject = 6,
}

// ---------------- SHA-512（FIPS 180-4，零依赖） ----------------
const H0: [u64; 8] = [
    0x6A09E667F3BCC908, 0xBB67AE8584CAA73B, 0x3C6EF372FE94F82B, 0xA54FF53A5F1D36F1,
    0x510E527FADE682D1, 0x9B05688C2B3E6C1F, 0x1F83D9ABFB41BD6B, 0x5BE0CD19137E2179,
];
const K: [u64; 80] = [
    0x428A2F98D728AE22, 0x7137449123EF65CD, 0xB5C0FBCFEC4D3B2F, 0xE9B5DBA58189DBBC,
    0x3956C25BF348B538, 0x59F111F1B605D019, 0x923F82A4AF194F9B, 0xAB1C5ED5DA6D8118,
    0xD807AA98A3030242, 0x12835B0145706FBE, 0x243185BE4EE4B28C, 0x550C7DC3D5FFB4E2,
    0x72BE5D74F27B896F, 0x80DEB1FE3B1696B1, 0x9BDC06A725C71235, 0xC19BF174CF692694,
    0xE49B69C19EF14AD2, 0xEFBE4786384F25E3, 0x0FC19DC68B8CD5B5, 0x240CA1CC77AC9C65,
    0x2DE92C6F592B0275, 0x4A7484AA6EA6E483, 0x5CB0A9DCBD41FBD4, 0x76F988DA831153B5,
    0x983E5152EE66DFAB, 0xA831C66D2DB43210, 0xB00327C898FB213F, 0xBF597FC7BEEF0EE4,
    0xC6E00BF33DA88FC2, 0xD5A79147930AA725, 0x06CA6351E003826F, 0x142929670A0E6E70,
    0x27B70A8546D22FFC, 0x2E1B21385C26C926, 0x4D2C6DFC5AC42AED, 0x53380D139D95B3DF,
    0x650A73548BAF63DE, 0x766A0ABB3C77B2A8, 0x81C2C92E47EDAEE6, 0x92722C851482353B,
    0xA2BFE8A14CF10364, 0xA81A664BBC423001, 0xC24B8B70D0F89791, 0xC76C51A30654BE30,
    0xD192E819D6EF5218, 0xD69906245565A910, 0xF40E35855771202A, 0x106AA07032BBD1B8,
    0x19A4C116B8D2D0C8, 0x1E376C085141AB53, 0x2748774CDF8EEB99, 0x34B0BCB5E19B48A8,
    0x391C0CB3C5C95A63, 0x4ED8AA4AE3418ACB, 0x5B9CCA4F7763E373, 0x682E6FF3D6B2B8A3,
    0x748F82EE5DEFB2FC, 0x78A5636F43172F60, 0x84C87814A1F0AB72, 0x8CC702081A6439EC,
    0x90BEFFFA23631E28, 0xA4506CEBDE82BDE9, 0xBEF9A3F7B2C67915, 0xC67178F2E372532B,
    0xCA273ECEEA26619C, 0xD186B8C721C0C207, 0xEADA7DD6CDE0EB1E, 0xF57D4F7FEE6ED178,
    0x06F067AA72176FBA, 0x0A637DC5A2C898A6, 0x113F9804BEF90DAE, 0x1B710B35131C471B,
    0x28DB77F523047D84, 0x32CAAB7B40C72493, 0x3C9EBE0A15C9BEBC, 0x431D67C49C100D4C,
    0x4CC5D4BECB3E42B6, 0x597F299CFC657E2A, 0x5FCB6FAB3AD6FAEC, 0x6C44198C4A475817,
];

fn sha512(input: &[u8]) -> [u8; 64] {
    let bitlen = (input.len() as u128).wrapping_mul(8);
    let mut msg = input.to_vec();
    msg.push(0x80);
    while msg.len() % 128 != 112 {
        msg.push(0);
    }
    msg.extend_from_slice(&bitlen.to_be_bytes());

    let mut h = H0;
    for block in msg.chunks_exact(128) {
        let mut w = [0u64; 80];
        for i in 0..16 {
            w[i] = u64::from_be_bytes(block[i * 8..i * 8 + 8].try_into().unwrap());
        }
        for i in 16..80 {
            let s0 = w[i - 15].rotate_right(1) ^ w[i - 15].rotate_right(8) ^ (w[i - 15] >> 7);
            let s1 = w[i - 2].rotate_right(19) ^ w[i - 2].rotate_right(61) ^ (w[i - 2] >> 6);
            w[i] = w[i - 16]
                .wrapping_add(s0)
                .wrapping_add(w[i - 7])
                .wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for i in 0..80 {
            let s1 = e.rotate_right(14) ^ e.rotate_right(18) ^ e.rotate_right(41);
            let ch = (e & f) ^ ((!e) & g);
            let t1 = hh
                .wrapping_add(s1)
                .wrapping_add(ch)
                .wrapping_add(K[i])
                .wrapping_add(w[i]);
            let s0 = a.rotate_right(28) ^ a.rotate_right(34) ^ a.rotate_right(39);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g;
            g = f;
            f = e;
            e = d.wrapping_add(t1);
            d = c;
            c = b;
            b = a;
            a = t1.wrapping_add(t2);
        }
        h[0] = h[0].wrapping_add(a);
        h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c);
        h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e);
        h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g);
        h[7] = h[7].wrapping_add(hh);
    }
    let mut out = [0u8; 64];
    for i in 0..8 {
        out[i * 8..i * 8 + 8].copy_from_slice(&h[i].to_be_bytes());
    }
    out
}

const HEX: &[u8; 16] = b"0123456789abcdef";

/// 复刻网页 hash_pass：sha512(密码+盐) 小写 hex，每字节若以 0 开头去掉该 0，再整体大写。
fn web_hash(password: &str) -> String {
    let salt = dec_str(&E_SALT);
    let mut data = password.as_bytes().to_vec();
    data.extend_from_slice(salt.as_bytes());
    let digest = sha512(&data);

    let mut low = String::with_capacity(128);
    for b in digest.iter() {
        low.push(HEX[(b >> 4) as usize] as char);
        low.push(HEX[(b & 0x0F) as usize] as char);
    }
    let lb = low.as_bytes();
    let mut up = String::with_capacity(128);
    for i in (0..128).step_by(2) {
        let pair = if lb[i] == b'0' {
            &lb[i + 1..i + 2]
        } else {
            &lb[i..i + 2]
        };
        for &ch in pair {
            up.push((ch as char).to_ascii_uppercase());
        }
    }
    up
}

fn secure_token(n: usize) -> Option<String> {
    if n == 0 {
        return None;
    }
    let alpha = dec(&E_ALPHA);
    let mut rand = vec![0u8; n];
    if !guard::secure_fill(&mut rand) {
        return None;
    }
    let mut out = String::with_capacity(n);
    for b in rand {
        out.push(alpha[(b as usize) % 62] as char);
    }
    Some(out)
}

fn secret(sel: i32) -> Option<String> {
    match sel {
        1 => Some(dec_str(&E_SQL_USER)),
        2 => Some(dec_str(&E_SQL_PWD)),
        3 => Some(dec_str(&E_MY_USER)),
        4 => Some(dec_str(&E_MY_PWD)),
        _ => None,
    }
}

// ---------------- C ABI：单一无语义入口 ----------------
const CAP: usize = 256;

#[repr(C)]
pub struct COut {
    code: c_int,
    len: c_int,
    buf: [u8; CAP],
}

/// op: 1=取凭据(sel) 2=口令摘要(input=明文口令) 3=随机令牌(input=个数)
/// sel: 1 SQL账号 2 SQL口令 3 MySQL账号 4 MySQL口令
///
/// # Safety
/// `input` 为 NUL 结尾 UTF-8 或 NULL；`out` 指向有效 COut。
#[no_mangle]
pub unsafe extern "C" fn ec_run(op: c_int, sel: c_int, input: *const c_char,
                                out: *mut COut) -> c_int {
    if guard::is_unsafe_env() {
        return E::EnvReject as c_int;
    }
    if out.is_null() {
        return E::BadInput as c_int;
    }
    let r = &mut *out;
    r.code = 0;
    r.len = 0;
    r.buf = [0u8; CAP];

    let read_in = |p: *const c_char| -> String {
        if p.is_null() {
            String::new()
        } else {
            std::ffi::CStr::from_ptr(p).to_string_lossy().into_owned()
        }
    };

    // 第二道：解析后、产出前再检一次。
    if guard::is_unsafe_env() {
        return E::EnvReject as c_int;
    }

    let result: Result<String, E> = match op {
        1 => secret(sel).ok_or(E::BadInput),
        2 => {
            let pw = read_in(input);
            if pw.is_empty() || pw.len() > 256 {
                return E::BadInput as c_int;
            }
            Ok(web_hash(&pw))
        }
        3 => {
            let txt = read_in(input);
            let n: usize = txt.trim().parse().unwrap_or(64).clamp(1, CAP);
            secure_token(n).ok_or(E::RngFailed)
        }
        _ => Err(E::BadInput),
    };

    // 第三道：写回前最后一检。
    if guard::is_unsafe_env() {
        return E::EnvReject as c_int;
    }

    match result {
        Ok(s) => {
            let b = s.as_bytes();
            let n = b.len().min(CAP);
            r.buf[..n].copy_from_slice(&b[..n]);
            r.len = n as c_int;
            0
        }
        Err(e) => e as c_int,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sha512_abc_vector() {
        // NIST: sha512("abc")
        let hex: String = sha512(b"abc")
            .iter()
            .map(|b| format!("{:02x}", b))
            .collect();
        assert_eq!(
            hex,
            "ddaf35a193617abacc417349ae20413112e6fa4e89a97ea20a9eeee64b55d39a\
             2192992a274fc1a836ba3c23a3feebbd454d4423643ce80e2a9ac94fa54ca49f"
        );
    }

    #[test]
    fn web_hash_matches_php() {
        assert_eq!(
            web_hash("test123"),
            "DF6A8F2294C7B8F45AD95E4B17D3D3EED562BBC6D173E7FEBEB1F922F1982F483\
             1B1D6D1BF111A9EECAC98D11CCDAB34CAF2E90BCCBA2A7C13C5AEF58"
        );
        assert_eq!(
            web_hash(""),
            "24853590D5614BA55660F5349436FAC51081C1C05A7617D88CC35BBC64A1D96D\
             E9F935610925D8883B16273D7727D12D4AF2802FDF78F59E2AD719ED76FA10"
        );
    }

    #[test]
    fn secrets_decode() {
        assert_eq!(secret(1).unwrap(), "sa");
        assert_eq!(secret(2).unwrap(), "aionchs.com");
        assert_eq!(secret(3).unwrap(), "root");
        assert_eq!(secret(4).unwrap(), "aionchs.com");
        assert!(secret(9).is_none());
    }

    #[test]
    fn token_len_and_charset() {
        let t = secure_token(64).unwrap();
        assert_eq!(t.len(), 64);
        assert!(t.bytes().all(|b| b.is_ascii_alphanumeric()));
    }
}
