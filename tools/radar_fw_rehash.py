#!/usr/bin/env python3
"""Recompute the XOR checksum byte and appended SHA-256 of an ESP32(-S3) app image
after editing it (e.g. same-length string/HTML patches in the DROM segment).
Usage: python3 radar_fw_rehash.py in_app_image.bin out_app_image.bin
Refuses images whose project name isn't 'radar21en' (the device's local OTA rejects those too)."""
import sys, struct, hashlib, functools, operator

def rehash(img: bytearray) -> bytearray:
    assert img[0] == 0xE9, 'not an ESP app image (magic != 0xE9)'
    nseg, hash_appended = img[1], img[23]
    pos, x = 24, 0xEF
    for _ in range(nseg):
        _addr, ln = struct.unpack('<II', img[pos:pos + 8])
        x ^= functools.reduce(operator.xor, img[pos + 8:pos + 8 + ln], 0)
        pos += 8 + ln
    body_len = ((pos + 1) + 15) & ~15          # pad to 16 incl. checksum byte
    img = bytearray(img[:body_len]) + (bytearray(32) if hash_appended else bytearray())
    img[body_len - 1] = x
    if hash_appended:
        img[body_len:body_len + 32] = hashlib.sha256(img[:body_len]).digest()
    return img

if __name__ == '__main__':
    src, dst = sys.argv[1], sys.argv[2]
    img = bytearray(open(src, 'rb').read())
    proj = img[32 + 48:32 + 80].split(b'\0')[0].decode()
    if proj != 'radar21en':
        sys.exit(f'project name is {proj!r}, device expects radar21en')
    out = rehash(img)
    open(dst, 'wb').write(out)
    print(f'{dst}: {len(out)} bytes, checksum 0x{out[len(out)-33 if img[23] else -1]:02x}, '
          f'SHA-256 {out[-32:].hex() if img[23] else hashlib.sha256(out).hexdigest()}')
