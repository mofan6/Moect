"""Frame WeChat OPUS_RAW_V1 packets for the bundled FFmpeg decoder."""
import struct
from binascii import crc32

OPUS_HEADER = b'#!OPUS_RAW_V1'
_RATES = (8000, 12000, 16000, 24000, 48000)
_REVERSE = bytes(int(f'{i:08b}'[::-1], 2) for i in range(256))


def voice_extension(blob):
    return '.opusraw' if blob.startswith(OPUS_HEADER) else '.silk'


def _page(packet, sequence, position=0, flags=0):
    # One packet per Ogg page. Exact multiples of 255 need a zero terminator.
    full, tail = divmod(len(packet), 255)
    if full >= 255:
        raise ValueError('Oversized Opus packet')
    page = bytearray(struct.pack('<4sBBQIIIB', b'OggS', 0, flags, position, 1, sequence, 0, full+1))
    page.extend(b'\xff' * full + bytes([tail]))
    page.extend(packet)
    # Ogg uses non-reflected CRC-32 with no initial or final complement.
    check = crc32(page.translate(_REVERSE), 0xffffffff) ^ 0xffffffff
    page[22:26] = check.to_bytes(4, 'big').translate(_REVERSE)
    return page


def _samples(packet):
    # RFC 6716 §3.1. Ogg timestamps always use 48 kHz, even for 16 kHz speech.
    config, code = packet[0] >> 3, packet[0] & 3
    if config < 12:
        duration = (480, 960, 1920, 2880)[config % 4]
    elif config < 16:
        duration = (480, 960)[config % 2]
    else:
        duration = 120 << (config % 4)
    if code == 3 and len(packet) < 2:
        raise ValueError('Missing Opus frame count')
    count = packet[1] & 63 if code == 3 else (1, 2, 2)[code]
    if not 0 < duration * count <= 5760:
        raise ValueError('Invalid Opus duration')
    return duration * count


def ogg_opus(blob, cancel):
    """Losslessly wrap the length-prefixed packets without guessing offsets."""
    if len(blob) < 16 or not blob.startswith(OPUS_HEADER):
        raise ValueError('Incomplete Opus header')
    rate, channels, reserved = blob[13:16]
    if rate >= len(_RATES) or channels not in (1, 2) or reserved:
        raise ValueError('Unknown Opus header')
    head = struct.pack('<8sBBHIhB', b'OpusHead', 1, channels, 0, _RATES[rate], 0, 0)
    output = _page(head, 0, flags=2)
    output.extend(_page(b'OpusTags' + bytes(8), 1))
    offset, sequence, position = 16, 2, 0
    has_audio = False
    while offset < len(blob):
        cancel()
        if offset + 2 > len(blob) or sequence - 2 >= 30000:
            raise ValueError('Invalid Opus stream length')
        size = struct.unpack_from('<H', blob, offset)[0]
        offset += 2
        if offset + size > len(blob):
            raise ValueError('Truncated Opus packet')
        # Preserve a lost 20 ms slot with a standard Opus silence packet.
        packet = blob[offset:offset+size] if size else b'\xf8\xff\xfe'
        has_audio = has_audio or size > 0
        offset += size
        position += _samples(packet)
        if position > 48_000 * 60 * 30:
            raise ValueError('Excessive Opus duration')
        output.extend(_page(packet, sequence, position, 4 if offset == len(blob) else 0))
        sequence += 1
    if not has_audio:
        raise ValueError('Empty Opus stream')
    return output, position
