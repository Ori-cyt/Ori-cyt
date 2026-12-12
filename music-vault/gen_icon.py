# -*- coding: utf-8 -*-
"""生成 app.ico（纯标准库，不依赖 Pillow）"""
import os
import struct

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.ico")

C1 = (243, 208, 150)   # 暖金亮部
C2 = (198, 126, 44)    # 暖金暗部
WHITE = (32, 24, 14)   # 图形改用深墨色，在暖金底上更清晰


def inside_note(u, v):
    # 两个音符头
    for cx, cy in ((0.345, 0.705), (0.665, 0.645)):
        if (u - cx) ** 2 + (v - cy) ** 2 <= 0.088 ** 2:
            return True
    # 两根符干
    if 0.398 <= u <= 0.452 and 0.235 <= v <= 0.705:
        return True
    if 0.718 <= u <= 0.772 and 0.175 <= v <= 0.645:
        return True
    # 符杠（向右下倾斜）
    if 0.398 <= u <= 0.772:
        top = 0.255 - (u - 0.398) * 0.075
        if top <= v <= top + 0.105:
            return True
    return False


def render(size, ss=3):
    n = size * ss
    acc = [[[0, 0, 0, 0] for _ in range(size)] for _ in range(size)]
    for y in range(n):
        v = (y + 0.5) / n
        for x in range(n):
            u = (x + 0.5) / n
            # 圆角方形的距离场
            r = 0.22
            dx = max(r - u, 0, u - (1 - r))
            dy = max(r - v, 0, v - (1 - r))
            if dx * dx + dy * dy > r * r:
                continue
            t = (u * 0.55 + v * 0.45)
            col = (
                int(C1[0] + (C2[0] - C1[0]) * t),
                int(C1[1] + (C2[1] - C1[1]) * t),
                int(C1[2] + (C2[2] - C1[2]) * t),
            )
            if inside_note(u, v):
                col = WHITE
            cell = acc[y // ss][x // ss]
            cell[0] += col[0]
            cell[1] += col[1]
            cell[2] += col[2]
            cell[3] += 1
    total = ss * ss
    rows = []
    for y in range(size):
        row = bytearray()
        for x in range(size):
            c = acc[y][x]
            if c[3] == 0:
                row += b"\x00\x00\x00\x00"
            else:
                row += bytes((c[2] // c[3], c[1] // c[3], c[0] // c[3],
                              min(255, int(255 * c[3] / total))))
        rows.append(bytes(row))
    return rows


def dib(rows, size):
    header = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, 0, 0, 0, 0, 0)
    data = header
    for y in range(size - 1, -1, -1):
        data += rows[y]
    # AND 掩码：32 位图也要有，全 0 表示不透明
    row_bytes = ((size + 31) // 32) * 4
    data += b"\x00" * (row_bytes * size)
    return data


def main():
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []
    for s in sizes:
        ss = 4 if s <= 48 else 2
        images.append((s, dib(render(s, ss), s)))
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = 6 + 16 * len(images)
    entries, blobs = b"", b""
    for s, data in images:
        entries += struct.pack("<BBBBHHII", 0 if s == 256 else s, 0 if s == 256 else s,
                               0, 0, 1, 32, len(data), offset)
        blobs += data
        offset += len(data)
    with open(OUT, "wb") as f:
        f.write(header + entries + blobs)
    print("已生成", OUT, os.path.getsize(OUT), "字节")


if __name__ == "__main__":
    main()
