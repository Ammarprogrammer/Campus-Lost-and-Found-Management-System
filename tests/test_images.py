import binascii
import struct
import zlib


def make_test_png(first_color=(31, 92, 151, 255), second_color=(235, 190, 83, 255)):
    width, height = 96, 64
    pixels = bytearray()
    for y in range(height):
        pixels.append(0)
        for x in range(width):
            pixels.extend(first_color if (x + y) % 18 < 9 else second_color)

    def chunk(kind, data):
        checksum = binascii.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", checksum)

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(pixels))) + chunk(b"IEND", b"")


PNG_BYTES = make_test_png()
PNG2_BYTES = make_test_png((48, 132, 87, 255), (229, 115, 115, 255))
