//! 第 1 层分块变换主流程：字节置换 + 系统分块变换，两方向互为逆运算；
//! 末尾不足一块原样保留，任意长度无损往返。

use crate::capi::Session;
use crate::obf;

pub type ProgressFn = extern "C" fn(done: u64, total: u64, ctx: usize);

#[inline]
fn byte_inverse(x: u8) -> u8 {
    match x {
        0x7F => 0x00,
        0x80 => 0xFF,
        v if v < 0x80 => v.wrapping_add(1),
        v => v.wrapping_sub(1),
    }
}

#[inline]
fn byte_forward(x: u8) -> u8 {
    match x {
        0x00 => 0x7F,
        0xFF => 0x80,
        v if v < 0x80 => v.wrapping_sub(1),
        v => v.wrapping_add(1),
    }
}

/// 是否为本工具可识别的封装格式。
pub fn is_wrapped(data: &[u8]) -> bool {
    data.len() >= 4 && data[..4] == obf::magic()
}

struct Prog<'a> {
    cb: Option<ProgressFn>,
    ctx: usize,
    _m: std::marker::PhantomData<&'a ()>,
}

impl<'a> Prog<'a> {
    fn report(&self, done: u64, total: u64) {
        if let Some(f) = self.cb {
            f(done, total, self.ctx);
        }
    }
}

/// 解开封装。
pub fn unwrap(
    data: &[u8],
    progress: Option<ProgressFn>,
    ctx: usize,
) -> Result<Vec<u8>, i32> {
    if !is_wrapped(data) {
        return Err(1);
    }
    let body = &data[4..];
    let salt = obf::salt();
    let container = obf::container();
    let provider = obf::provider();
    let session = Session::open(&salt, &container, &provider).ok_or(7)?;
    let x = obf::xor_pad();
    let nblocks = body.len() / 8;
    let mut out = vec![0u8; body.len()];
    let pg = Prog {
        cb: progress,
        ctx,
        _m: std::marker::PhantomData,
    };
    for i in 0..nblocks {
        let off = i * 8;
        let blk = session.block(&body[off..off + 8], false).ok_or(8)?;
        for j in 0..8 {
            out[off + j] = byte_inverse(blk[j]) ^ x[j];
        }
        if (i & 0x3FF) == 0 {
            pg.report(i as u64, nblocks as u64);
        }
    }
    let tail = nblocks * 8;
    out[tail..].copy_from_slice(&body[tail..]);
    pg.report(nblocks as u64, nblocks as u64);
    Ok(out)
}

/// 生成封装。
pub fn wrap(
    data: &[u8],
    progress: Option<ProgressFn>,
    ctx: usize,
) -> Result<Vec<u8>, i32> {
    let salt = obf::salt();
    let container = obf::container();
    let provider = obf::provider();
    let session = Session::open(&salt, &container, &provider).ok_or(7)?;
    let x = obf::xor_pad();
    let nblocks = data.len() / 8;
    let mut out = Vec::with_capacity(4 + data.len());
    out.extend_from_slice(&obf::magic());
    let mut body = vec![0u8; data.len()];
    let pg = Prog {
        cb: progress,
        ctx,
        _m: std::marker::PhantomData,
    };
    for i in 0..nblocks {
        let off = i * 8;
        let mut pre = [0u8; 8];
        for j in 0..8 {
            pre[j] = byte_forward(data[off + j] ^ x[j]);
        }
        let c = session.block(&pre, true).ok_or(8)?;
        body[off..off + 8].copy_from_slice(&c);
        if (i & 0x3FF) == 0 {
            pg.report(i as u64, nblocks as u64);
        }
    }
    let tail = nblocks * 8;
    body[tail..].copy_from_slice(&data[tail..]);
    out.extend_from_slice(&body);
    pg.report(nblocks as u64, nblocks as u64);
    Ok(out)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn constants_decode() {
        assert_eq!(obf::magic(), [0xCC, 0xA0, 0xB7, 0xD0]);
        assert_eq!(obf::salt(), [0xff, 0x41, 0x54, 0x73, 0x84, 0x9a, 0xc8, 0xa6]);
        assert_eq!(obf::xor_pad(), [0x88, 0xff, 0xa7, 0xa4, 0x23, 0x78, 0x44, 0xa0]);
        assert_eq!(obf::container(), "SBENCRYPTIONKEYCONTAINER10");
    }

    #[test]
    fn roundtrip_random_lengths() {
        for len in [0usize, 1, 7, 8, 9, 15, 16, 17, 24, 27, 1000, 4096] {
            let data: Vec<u8> = (0..len).map(|i| (i * 31 + 7) as u8).collect();
            let wrapped = wrap(&data, None, 0).unwrap();
            assert!(is_wrapped(&wrapped));
            assert_eq!(wrapped.len(), len + 4);
            let back = unwrap(&wrapped, None, 0).unwrap();
            assert_eq!(back, data, "len {}", len);
        }
    }

    #[test]
    fn byte_maps_inverse() {
        for v in 0..=255u16 {
            let v = v as u8;
            assert_eq!(byte_inverse(byte_forward(v)), v);
            assert_eq!(byte_forward(byte_inverse(v)), v);
        }
    }
}
