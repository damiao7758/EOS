# -*- coding: utf-8 -*-
"""
EOS 客户端文件加解密核心。

通过系统自带的加密服务完成文件的加密与解密，两个方向互为逆运算，
按固定分块处理，文件末尾不足一块的部分原样保留，因此任意长度、任意
内容都可以无损地往返转换。

仅依赖 Windows 系统组件，通过 ctypes 调用，无需第三方库。
by:damiao
"""
import ctypes
from ctypes import wintypes, c_void_p, c_ulong, byref, create_string_buffer

_adv = ctypes.windll.advapi32

# --- 内部参数（程序运行所需，请勿改动） ---
_MAGIC = bytes.fromhex("cca0b7d0")
_SALT  = bytes.fromhex("ff415473849ac8a6")
_XOR   = bytes.fromhex("88ffa7a4" + "237844a0")
_CONTAINER = "SBENCRYPTIONKEYCONTAINER10"
_PROVIDER  = "Microsoft Enhanced Cryptographic Provider v1.0"
_PROV_RSA_FULL      = 1
_CRYPT_NEWKEYSET    = 0x00000008
_CRYPT_EXPORTABLE   = 0x00000001
_CALG_MD5  = 0x00008003
_CALG_DES  = 0x00006801
_FLAG_KEY  = 0x00800000


class EOSError(Exception):
    pass


def _winerr(prefix):
    err = ctypes.get_last_error()
    raise EOSError(f"{prefix} 失败 (Windows 错误码 0x{err & 0xffffffff:08X} / {err})")


def _acquire_key():
    """准备系统加密上下文与会话密钥，返回对应句柄。"""
    hProv = c_void_p()
    ok = _adv.CryptAcquireContextW(byref(hProv), wintypes.LPCWSTR(_CONTAINER),
                                   None, _PROV_RSA_FULL, 0)
    if not ok:
        # 容器不存在则先创建
        ok = _adv.CryptAcquireContextW(byref(hProv), wintypes.LPCWSTR(_CONTAINER),
                                       wintypes.LPCWSTR(_PROVIDER),
                                       _PROV_RSA_FULL, _CRYPT_NEWKEYSET)
    if not ok:
        _winerr("初始化加密环境")

    hHash = c_void_p()
    if not _adv.CryptCreateHash(hProv, _CALG_MD5, None, 0, byref(hHash)):
        _winerr("初始化加密环境")
    if not _adv.CryptHashData(hHash, _SALT, len(_SALT), 0):
        _winerr("初始化加密环境")

    hKey = c_void_p()
    if not _adv.CryptDeriveKey(hProv, _CALG_DES, hHash, 0x800000, byref(hKey)):
        _winerr("初始化加密环境")
    _adv.CryptDestroyHash(hHash)
    return hProv, hKey


def _release(hProv, hKey):
    if hKey:
        _adv.CryptDestroyKey(hKey)
    if hProv:
        _adv.CryptReleaseContext(hProv, 0)


# --- 字节变换（加密前 / 解密后各用一次，互为反函数） ---
def _byte_inverse(x):
    if x == 0x7F:
        return 0x00
    if x == 0x80:
        return 0xFF
    return (x + 1) & 0xFF if x < 0x80 else (x - 1) & 0xFF


def _byte_forward(x):
    if x == 0x00:
        return 0x7F
    if x == 0xFF:
        return 0x80
    return (x - 1) & 0xFF if x < 0x80 else (x + 1) & 0xFF


def _crypt_block(hKey, block, encrypt):
    """处理单个数据块（各块相互独立）。"""
    buf = create_string_buffer(bytes(block), 16)
    ln = c_ulong(8)
    if encrypt:
        ok = _adv.CryptEncrypt(hKey, None, 1, 0, buf, byref(ln), 16)
    else:
        ok = _adv.CryptDecrypt(hKey, None, 1, 0, buf, byref(ln))
    if not ok:
        _winerr("加密" if encrypt else "解密")
    return buf.raw[:8]


def decrypt_bytes(data, progress=None):
    """解密一段字节，返回还原后的原始内容。"""
    if len(data) < 4 or data[:4] != _MAGIC:
        raise EOSError("不是有效的加密文件，无法解密")
    body = data[4:]
    nblocks = len(body) // 8
    hProv, hKey = _acquire_key()
    try:
        out = bytearray(len(body))
        for i in range(nblocks):
            off = i * 8
            blk = _crypt_block(hKey, body[off:off + 8], False)
            for j in range(8):
                out[off + j] = _byte_inverse(blk[j]) ^ _XOR[j]
            if progress and (i & 0x3FF) == 0:
                progress(i, nblocks)
        # 末尾不足一块的部分原样保留
        out[nblocks * 8:] = body[nblocks * 8:]
        if progress:
            progress(nblocks, nblocks)
        return bytes(out)
    finally:
        _release(hProv, hKey)


def encrypt_bytes(data, progress=None):
    """加密一段字节，返回带标识头的结果。"""
    nblocks = len(data) // 8
    hProv, hKey = _acquire_key()
    try:
        out = bytearray(len(data))
        for i in range(nblocks):
            off = i * 8
            pre = bytes(_byte_forward(data[off + j] ^ _XOR[j]) for j in range(8))
            out[off:off + 8] = _crypt_block(hKey, pre, True)
            if progress and (i & 0x3FF) == 0:
                progress(i, nblocks)
        out[nblocks * 8:] = data[nblocks * 8:]
        if progress:
            progress(nblocks, nblocks)
        return _MAGIC + bytes(out)
    finally:
        _release(hProv, hKey)


def is_encrypted(data):
    """判断给定字节是否为本工具可识别的加密文件。"""
    return len(data) >= 4 and data[:4] == _MAGIC
