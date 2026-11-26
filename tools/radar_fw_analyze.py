#!/usr/bin/env python3
"""Analyze an ESP32-S3 full flash dump (Radar 360 / radar21en) and extract partitions.
Usage: python3 radar_fw_analyze.py radar_full_16MB.bin [outdir]
No external deps (esptool not required)."""
import sys, os, struct, hashlib, zlib, json

TYPES = {0: 'app', 1: 'data'}
APP_SUB = {0x00: 'factory', 0x20: 'test', **{0x10 + i: f'ota_{i}' for i in range(16)}}
DATA_SUB = {0x00: 'ota', 0x01: 'phy', 0x02: 'nvs', 0x03: 'coredump', 0x04: 'nvs_keys',
            0x05: 'efuse', 0x06: 'undefined', 0x80: 'esphttpd', 0x81: 'fat', 0x82: 'spiffs', 0x83: 'littlefs'}
CHIP = {0: 'ESP32', 2: 'ESP32-S2', 5: 'ESP32-C3', 9: 'ESP32-S3', 12: 'ESP32-C2', 13: 'ESP32-C6', 16: 'ESP32-H2'}

def cstr(b):
    return b.split(b'\0', 1)[0].decode('latin-1')

def parse_ptable(d, off=0x8000):
    parts, md5_ok = [], None
    for i in range(0, 0xC00, 32):
        e = d[off + i: off + i + 32]
        magic = struct.unpack('<H', e[:2])[0]
        if magic == 0x50AA:
            t, st, poff, size = struct.unpack('<BBII', e[2:12])
            label = cstr(e[12:28]); flags = struct.unpack('<I', e[28:32])[0]
            sub = APP_SUB.get(st) if t == 0 else DATA_SUB.get(st)
            parts.append(dict(label=label, type=TYPES.get(t, hex(t)), subtype=sub or hex(st),
                              offset=poff, size=size, encrypted=bool(flags & 1)))
        elif magic == 0xEBEB:
            md5_ok = hashlib.md5(d[off:off + i]).digest() == e[16:32]
        else:
            break
    return parts, md5_ok

def parse_otadata(d, part):
    entries = []
    for s in range(2):
        e = d[part['offset'] + s * 0x1000: part['offset'] + s * 0x1000 + 32]
        seq, label, state, crc = struct.unpack('<I20sII', e)
        # ESP-IDF otatool: crc = binascii.crc32(pack('I', seq), 0xFFFFFFFF)
        calc = zlib.crc32(struct.pack('<I', seq), 0xFFFFFFFF) & 0xFFFFFFFF
        st = {0: 'NEW', 1: 'PENDING_VERIFY', 2: 'VALID', 3: 'INVALID', 4: 'ABORTED', 0xFFFFFFFF: 'UNDEFINED'}.get(state, hex(state))
        entries.append(dict(sector=s, seq=seq, state=st, crc_ok=(crc == calc), blank=(seq == 0xFFFFFFFF)))
    return entries

def parse_image(d, base, maxlen):
    if d[base] != 0xE9:
        return None
    nseg = d[base + 1]
    spi_mode, spi_sz_freq = d[base + 2], d[base + 3]
    entry = struct.unpack('<I', d[base + 4: base + 8])[0]
    ext = d[base + 8: base + 24]
    chip_id = struct.unpack('<H', ext[4:6])[0]
    hash_appended = ext[15]
    pos = base + 24
    segs = []
    chk = 0xEF
    for _ in range(nseg):
        addr, ln = struct.unpack('<II', d[pos: pos + 8])
        segs.append(dict(load_addr=hex(addr), length=ln, file_off=pos + 8 - base))
        pos += 8 + ln
        if pos - base > maxlen:
            return dict(error='segments run past partition')
    # checksum: XOR of all segment data, stored in last byte of 16-byte-aligned padding
    x = 0xEF
    p = base + 24
    for s in segs:
        data = d[base + s['file_off']: base + s['file_off'] + s['length']]
        # fast xor
        import functools, operator
        x ^= functools.reduce(operator.xor, data, 0)
    pad_end = ((pos - base) + 1 + 15) & ~15
    chk_byte = d[base + pad_end - 1]
    img_len = pad_end
    digest_stored = None
    if hash_appended:
        digest_stored = d[base + img_len: base + img_len + 32].hex()
        sha_calc = hashlib.sha256(d[base: base + img_len]).hexdigest()
        total = img_len + 32
    else:
        sha_calc = None
        total = img_len
    info = dict(chip=CHIP.get(chip_id, chip_id), entry=hex(entry), segments=segs, checksum_ok=(chk_byte == x),
                hash_appended=bool(hash_appended), image_len=total,
                sha256_of_body=sha_calc, sha256_appended=digest_stored,
                sha256_match=(sha_calc == digest_stored) if hash_appended else None,
                sha256_of_full_image=hashlib.sha256(d[base: base + total]).hexdigest())
    # Secure boot v2 signature block? (4K aligned after image, magic 0xE7)
    sb_off = (total + 0xFFF) & ~0xFFF
    if sb_off + 4 <= maxlen and d[base + sb_off] == 0xE7:
        info['secure_boot_sig_block_at'] = hex(sb_off)
    # esp_app_desc_t right after first segment header
    ad = base + 24 + 8
    if struct.unpack('<I', d[ad: ad + 4])[0] == 0xABCD5432:
        info['app_desc'] = dict(secure_version=struct.unpack('<I', d[ad + 4: ad + 8])[0],
                                version=cstr(d[ad + 16: ad + 48]), project=cstr(d[ad + 48: ad + 80]),
                                time=cstr(d[ad + 80: ad + 96]), date=cstr(d[ad + 96: ad + 112]),
                                idf_ver=cstr(d[ad + 112: ad + 144]), elf_sha256=d[ad + 144: ad + 176].hex())
    return info

def main():
    src = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(os.path.abspath(src)), 'extracted')
    d = open(src, 'rb').read()
    os.makedirs(out, exist_ok=True)
    report = dict(source=os.path.basename(src), size=len(d), sha256=hashlib.sha256(d).hexdigest())
    report['bootloader'] = parse_image(d, 0, 0x8000)
    parts, md5ok = parse_ptable(d)
    report['partition_table_md5_ok'] = md5ok
    report['partitions'] = parts
    for p in parts:
        raw = d[p['offset']: p['offset'] + p['size']]
        p['blank'] = raw.count(0xFF) == len(raw)
        with open(os.path.join(out, f"{p['label']}.bin"), 'wb') as f:
            f.write(raw)
        if p['type'] == 'app':
            img = parse_image(d, p['offset'], p['size'])
            p['image'] = img
            if img and 'image_len' in img:
                with open(os.path.join(out, f"{p['label']}_app_image.bin"), 'wb') as f:
                    f.write(raw[:img['image_len']])
        if p['subtype'] == 'ota':
            ents = parse_otadata(d, p)
            p['otadata'] = ents
            nota = sum(1 for q in parts if q['subtype'].startswith('ota_'))
            good = [e for e in ents if not e['blank'] and e['crc_ok']]
            if good:
                best = max(good, key=lambda e: e['seq'])
                report['boot_slot'] = f"ota_{(best['seq'] - 1) % nota}"
            else:
                report['boot_slot'] = 'ota_0 (otadata blank -> default first app)'
    with open(os.path.join(out, 'bootloader.bin'), 'wb') as f:
        f.write(d[0:0x8000])
    with open(os.path.join(out, 'partition-table.bin'), 'wb') as f:
        f.write(d[0x8000:0x9000])
    json.dump(report, open(os.path.join(out, 'report.json'), 'w'), indent=2)
    print(json.dumps(report, indent=2))

if __name__ == '__main__':
    main()
