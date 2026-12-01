//! 内部分组处理原语：MD5、DES（单块）与派生流程的纯实现（零外部依赖）。
//! DES 部分按经过验证的位串算法实现（0-indexed 置换表，权威 pyDes 同款）。

// ---------------- MD5 ----------------

const MS: [u32; 64] = [
    7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22, 7, 12, 17, 22,
    5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20, 5, 9, 14, 20,
    4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23, 4, 11, 16, 23,
    6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21, 6, 10, 15, 21,
];

const MK: [u32; 64] = [
    0xd76aa478, 0xe8c7b756, 0x242070db, 0xc1bdceee,
    0xf57c0faf, 0x4787c62a, 0xa8304613, 0xfd469501,
    0x698098d8, 0x8b44f7af, 0xffff5bb1, 0x895cd7be,
    0x6b901122, 0xfd987193, 0xa679438e, 0x49b40821,
    0xf61e2562, 0xc040b340, 0x265e5a51, 0xe9b6c7aa,
    0xd62f105d, 0x02441453, 0xd8a1e681, 0xe7d3fbc8,
    0x21e1cde6, 0xc33707d6, 0xf4d50d87, 0x455a14ed,
    0xa9e3e905, 0xfcefa3f8, 0x676f02d9, 0x8d2a4c8a,
    0xfffa3942, 0x8771f681, 0x6d9d6122, 0xfde5380c,
    0xa4beea44, 0x4bdecfa9, 0xf6bb4b60, 0xbebfbc70,
    0x289b7ec6, 0xeaa127fa, 0xd4ef3085, 0x04881d05,
    0xd9d4d039, 0xe6db99e5, 0x1fa27cf8, 0xc4ac5665,
    0xf4292244, 0x432aff97, 0xab9423a7, 0xfc93a039,
    0x655b59c3, 0x8f0ccc92, 0xffeff47d, 0x85845dd1,
    0x6fa87e4f, 0xfe2ce6e0, 0xa3014314, 0x4e0811a1,
    0xf7537e82, 0xbd3af235, 0x2ad7d2bb, 0xeb86d391,
];

pub fn md5(input: &[u8]) -> [u8; 16] {
    let mut msg = input.to_vec();
    let bit_len = (input.len() as u64).wrapping_mul(8);
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bit_len.to_le_bytes());

    let mut a0: u32 = 0x67452301;
    let mut b0: u32 = 0xefcdab89;
    let mut c0: u32 = 0x98badcfe;
    let mut d0: u32 = 0x10325476;

    for chunk in msg.chunks_exact(64) {
        let mut m = [0u32; 16];
        for i in 0..16 {
            m[i] = u32::from_le_bytes([
                chunk[i * 4],
                chunk[i * 4 + 1],
                chunk[i * 4 + 2],
                chunk[i * 4 + 3],
            ]);
        }
        let (mut a, mut b, mut c, mut d) = (a0, b0, c0, d0);
        for i in 0..64 {
            let (f, g) = if i < 16 {
                ((b & c) | (!b & d), i)
            } else if i < 32 {
                ((d & b) | (!d & c), (5 * i + 1) % 16)
            } else if i < 48 {
                (b ^ c ^ d, (3 * i + 5) % 16)
            } else {
                (c ^ (b | !d), (7 * i) % 16)
            };
            let f = f
                .wrapping_add(a)
                .wrapping_add(MK[i])
                .wrapping_add(m[g]);
            a = d;
            d = c;
            c = b;
            b = b.wrapping_add(f.rotate_left(MS[i]));
        }
        a0 = a0.wrapping_add(a);
        b0 = b0.wrapping_add(b);
        c0 = c0.wrapping_add(c);
        d0 = d0.wrapping_add(d);
    }

    let mut out = [0u8; 16];
    out[0..4].copy_from_slice(&a0.to_le_bytes());
    out[4..8].copy_from_slice(&b0.to_le_bytes());
    out[8..12].copy_from_slice(&c0.to_le_bytes());
    out[12..16].copy_from_slice(&d0.to_le_bytes());
    out
}

// ---------------- DES（0-indexed 位串，pyDes 同款）----------------

const PC1: [usize; 56] = [
    56, 48, 40, 32, 24, 16, 8, 0, 57, 49, 41, 33, 25, 17,
    9, 1, 58, 50, 42, 34, 26, 18, 10, 2, 59, 51, 43, 35,
    62, 54, 46, 38, 30, 22, 14, 6, 61, 53, 45, 37, 29, 21,
    13, 5, 60, 52, 44, 36, 28, 20, 12, 4, 27, 19, 11, 3,
];
const ROT: [usize; 16] = [1, 1, 2, 2, 2, 2, 2, 2, 1, 2, 2, 2, 2, 2, 2, 1];
const PC2: [usize; 48] = [
    13, 16, 10, 23, 0, 4, 2, 27, 14, 5, 20, 9,
    22, 18, 11, 3, 25, 7, 15, 6, 26, 19, 12, 1,
    40, 51, 30, 36, 46, 54, 29, 39, 50, 44, 32, 47,
    43, 48, 38, 55, 33, 52, 45, 41, 49, 35, 28, 31,
];
const IP: [usize; 64] = [
    57, 49, 41, 33, 25, 17, 9, 1, 59, 51, 43, 35, 27, 19, 11, 3,
    61, 53, 45, 37, 29, 21, 13, 5, 63, 55, 47, 39, 31, 23, 15, 7,
    56, 48, 40, 32, 24, 16, 8, 0, 58, 50, 42, 34, 26, 18, 10, 2,
    60, 52, 44, 36, 28, 20, 12, 4, 62, 54, 46, 38, 30, 22, 14, 6,
];
const EXP: [usize; 48] = [
    31, 0, 1, 2, 3, 4, 3, 4, 5, 6, 7, 8,
    7, 8, 9, 10, 11, 12, 11, 12, 13, 14, 15, 16,
    15, 16, 17, 18, 19, 20, 19, 20, 21, 22, 23, 24,
    23, 24, 25, 26, 27, 28, 27, 28, 29, 30, 31, 0,
];
const PP: [usize; 32] = [
    15, 6, 19, 20, 28, 11, 27, 16, 0, 14, 22, 25,
    4, 17, 30, 9, 1, 7, 23, 13, 31, 26, 2, 8,
    18, 12, 29, 5, 21, 10, 3, 24,
];
const FP: [usize; 64] = [
    39, 7, 47, 15, 55, 23, 63, 31, 38, 6, 46, 14, 54, 22, 62, 30,
    37, 5, 45, 13, 53, 21, 61, 29, 36, 4, 44, 12, 52, 20, 60, 28,
    35, 3, 43, 11, 51, 19, 59, 27, 34, 2, 42, 10, 50, 18, 58, 26,
    33, 1, 41, 9, 49, 17, 57, 25, 32, 0, 40, 8, 48, 16, 56, 24,
];
const SBOX: [[u8; 64]; 8] = [
    [14,4,13,1,2,15,11,8,3,10,6,12,5,9,0,7,
     0,15,7,4,14,2,13,1,10,6,12,11,9,5,3,8,
     4,1,14,8,13,6,2,11,15,12,9,7,3,10,5,0,
     15,12,8,2,4,9,1,7,5,11,3,14,10,0,6,13],
    [15,1,8,14,6,11,3,4,9,7,2,13,12,0,5,10,
     3,13,4,7,15,2,8,14,12,0,1,10,6,9,11,5,
     0,14,7,11,10,4,13,1,5,8,12,6,9,3,2,15,
     13,8,10,1,3,15,4,2,11,6,7,12,0,5,14,9],
    [10,0,9,14,6,3,15,5,1,13,12,7,11,4,2,8,
     13,7,0,9,3,4,6,10,2,8,5,14,12,11,15,1,
     13,6,4,9,8,15,3,0,11,1,2,12,5,10,14,7,
     1,10,13,0,6,9,8,7,4,15,14,3,11,5,2,12],
    [7,13,14,3,0,6,9,10,1,2,8,5,11,12,4,15,
     13,8,11,5,6,15,0,3,4,7,2,12,1,10,14,9,
     10,6,9,0,12,11,7,13,15,1,3,14,5,2,8,4,
     3,15,0,6,10,1,13,8,9,4,5,11,12,7,2,14],
    [2,12,4,1,7,10,11,6,8,5,3,15,13,0,14,9,
     14,11,2,12,4,7,13,1,5,0,15,10,3,9,8,6,
     4,2,1,11,10,13,7,8,15,9,12,5,6,3,0,14,
     11,8,12,7,1,14,2,13,6,15,0,9,10,4,5,3],
    [12,1,10,15,9,2,6,8,0,13,3,4,14,7,5,11,
     10,15,4,2,7,12,9,5,6,1,13,14,0,11,3,8,
     9,14,15,5,2,8,12,3,7,0,4,10,1,13,11,6,
     4,3,2,12,9,5,15,10,11,14,1,7,6,0,8,13],
    [4,11,2,14,15,0,8,13,3,12,9,7,5,10,6,1,
     13,0,11,7,4,9,1,10,14,3,5,12,2,15,8,6,
     1,4,11,13,12,3,7,14,10,15,6,8,0,5,9,2,
     6,11,13,8,1,4,10,7,9,5,0,15,14,2,3,12],
    [13,2,8,4,6,15,11,1,10,9,3,14,5,0,12,7,
     1,15,13,8,10,3,7,4,12,5,6,11,0,14,9,2,
     7,11,4,1,9,12,14,2,0,6,10,13,15,3,5,8,
     2,1,14,7,4,10,8,13,15,12,9,0,3,5,6,11],
];

fn bytes_to_bits(b: &[u8]) -> Vec<u8> {
    let mut v = Vec::with_capacity(b.len() * 8);
    for &x in b {
        for i in (0..8).rev() {
            v.push((x >> i) & 1);
        }
    }
    v
}

fn bits_to_bytes(bits: &[u8]) -> [u8; 8] {
    let mut out = [0u8; 8];
    for (i, byte) in bits.chunks_exact(8).enumerate() {
        let mut v = 0u8;
        for &bit in byte {
            v = (v << 1) | bit;
        }
        out[i] = v;
    }
    out
}

fn permutate<const M: usize, const N: usize>(block: &[u8], table: &[usize; M]) -> [u8; M] {
    debug_assert_eq!(block.len(), N);
    let mut out = [0u8; M];
    for (i, &idx) in table.iter().enumerate() {
        out[i] = block[idx];
    }
    out
}

fn rotate_left(bits: &mut Vec<u8>, n: usize) {
    bits.rotate_left(n);
}

fn create_sub_keys(key_bits: &[u8]) -> [[u8; 48]; 16] {
    let perm = permutate::<56, 64>(key_bits, &PC1);
    let mut l: Vec<u8> = perm[..28].to_vec();
    let mut r: Vec<u8> = perm[28..].to_vec();
    let mut kn = [[0u8; 48]; 16];
    for i in 0..16 {
        rotate_left(&mut l, ROT[i]);
        rotate_left(&mut r, ROT[i]);
        let mut cd = l.clone();
        cd.extend_from_slice(&r);
        kn[i] = permutate::<48, 56>(&cd, &PC2);
    }
    kn
}

fn f_function(r: &[u8], subkey: &[u8; 48]) -> [u8; 32] {
    let expanded = permutate::<48, 32>(r, &EXP);
    let mut x = [0u8; 48];
    for i in 0..48 {
        x[i] = expanded[i] ^ subkey[i];
    }
    let mut bn = [0u8; 32];
    for j in 0..8 {
        let b = &x[j * 6..j * 6 + 6];
        let m = (b[0] << 1) + b[5];
        let n = (b[1] << 3) + (b[2] << 2) + (b[3] << 1) + b[4];
        let v = SBOX[j][(m as usize) * 16 + n as usize];
        let pos = j * 4;
        bn[pos] = (v & 8) >> 3;
        bn[pos + 1] = (v & 4) >> 2;
        bn[pos + 2] = (v & 2) >> 1;
        bn[pos + 3] = v & 1;
    }
    permutate::<32, 32>(&bn, &PP)
}

fn crypt_block(block: &[u8], key_bits: &[u8], encrypt: bool) -> [u8; 8] {
    let kn = create_sub_keys(key_bits);
    let block_bits = bytes_to_bits(block);
    let ip = permutate::<64, 64>(&block_bits, &IP);
    let mut l: Vec<u8> = ip[..32].to_vec();
    let mut r: Vec<u8> = ip[32..].to_vec();
    for i in 0..16 {
        let iter = if encrypt { i } else { 15 - i };
        let temp_r = r.clone();
        let f = f_function(&r, &kn[iter]);
        for k in 0..32 {
            r[k] = l[k] ^ f[k];
        }
        l = temp_r;
    }
    let mut pre = r;
    pre.extend_from_slice(&l);
    let fp = permutate::<64, 64>(&pre, &FP);
    bits_to_bytes(&fp)
}

// ---------------- 派生与引擎 ----------------

fn derive_des_key(digest: &[u8; 16]) -> Vec<u8> {
    let buf7 = &digest[..7];
    let mut bits = String::new();
    for &x in buf7 {
        bits.push_str(&format!("{:08b}", x));
    }
    let mut key = vec![0u8; 64];
    for i in 0..8 {
        let chunk = &bits[i * 7..(i + 1) * 7];
        let mut ones = 0u32;
        for (j, ch) in chunk.chars().enumerate() {
            let bit = if ch == '1' { 1 } else { 0 };
            key[i * 8 + j] = bit;
            ones += bit as u32;
        }
        key[i * 8 + 7] = (ones % 2 != 0) as u8;
    }
    key
}

#[derive(Clone)]
pub struct Engine {
    key: Vec<u8>,
}

impl Engine {
    pub fn from_salt(salt: &[u8]) -> Engine {
        let digest = md5(salt);
        Engine {
            key: derive_des_key(&digest),
        }
    }

    pub fn key_bytes(&self) -> [u8; 8] {
        bits_to_bytes(&self.key)
    }

    pub fn enc_block(&self, block: &[u8]) -> [u8; 8] {
        crypt_block(block, &self.key, true)
    }
    pub fn dec_block(&self, block: &[u8]) -> [u8; 8] {
        crypt_block(block, &self.key, false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn hex(b: &[u8]) -> String {
        b.iter().map(|x| format!("{:02x}", x)).collect()
    }
    fn hb(s: &str) -> [u8; 8] {
        let mut a = [0u8; 8];
        for i in 0..8 {
            a[i] = u8::from_str_radix(&s[i * 2..i * 2 + 2], 16).unwrap();
        }
        a
    }
    fn key_bits(b: &[u8; 8]) -> Vec<u8> {
        bytes_to_bits(b)
    }

    #[test]
    fn md5_known() {
        assert_eq!(
            hex(&md5(&[0xff, 0x41, 0x54, 0x73, 0x84, 0x9a, 0xc8, 0xa6])),
            "f6cc6e4ba8b1470644f022d83a9383bf"
        );
        assert_eq!(hex(&md5(b"")), "d41d8cd98f00b204e9800998ecf8427e");
        assert_eq!(hex(&md5(b"abc")), "900150983cd24fb0d6963f7d28e17f72");
    }

    #[test]
    fn derived_key_matches_cryptoapi() {
        let e = Engine::from_salt(&[0xff, 0x41, 0x54, 0x73, 0x84, 0x9a, 0xc8, 0xa6]);
        assert_eq!(hex(&e.key_bytes()), "f6661bc9bb44c58e");
    }

    #[test]
    fn des_fips_standard_vector() {
        let k = key_bits(&hb("133457799bbcdff1"));
        let ct = crypt_block(&hb("0123456789abcdef"), &k, true);
        assert_eq!(hex(&ct), "85e813540f0ab405");
        let pt = crypt_block(&ct, &k, false);
        assert_eq!(hex(&pt), "0123456789abcdef");
    }

    // 注：与系统加密服务逐字节对齐的向量在 core/api_tests 中用真实后端验证。
}
