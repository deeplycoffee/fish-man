"""Pure-stdlib PNG -> QR matrix decoder and terminal renderer."""
import struct
import zlib

VALID_SIZES = list(range(21, 178, 4))


def decode_png_gray(data):
    """Decode a non-interlaced PNG into (width, height, rows_of_0_255_ints)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    pos = 8
    idat = bytearray()
    plte = []
    w = h = bd = ct = inter = 0
    while pos + 8 <= len(data):
        ln = struct.unpack(">I", data[pos:pos + 4])[0]
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, bd, ct, comp, filt, inter = struct.unpack(">IIBBBBB", body)
        elif typ == b"PLTE":
            plte = [body[i:i + 3] for i in range(0, len(body), 3)]
        elif typ == b"IDAT":
            idat.extend(body)
        elif typ == b"IEND":
            break
    if inter:
        raise ValueError("interlaced PNG not supported")

    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ct]
    bpp_bits = channels * bd
    stride = (w * bpp_bits + 7) // 8
    raw = zlib.decompress(bytes(idat))
    prev = bytearray(stride)
    rows = []
    off = 0

    def paeth(a, b, c):
        p = a + b - c
        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
        if pa <= pb and pa <= pc:
            return a
        if pb <= pc:
            return b
        return c

    bpp_bytes = max(1, (bpp_bits + 7) // 8)
    for _y in range(h):
        ft = raw[off]
        line = bytearray(raw[off + 1:off + 1 + stride])
        off += 1 + stride
        if ft == 1:
            for i in range(bpp_bytes, stride):
                line[i] = (line[i] + line[i - bpp_bytes]) & 0xFF
        elif ft == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ft == 3:
            for i in range(stride):
                a = line[i - bpp_bytes] if i >= bpp_bytes else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif ft == 4:
            for i in range(stride):
                a = line[i - bpp_bytes] if i >= bpp_bytes else 0
                c = prev[i - bpp_bytes] if i >= bpp_bytes else 0
                line[i] = (line[i] + paeth(a, prev[i], c)) & 0xFF
        prev = line

        out = []
        if bd == 8:
            for x in range(w):
                base = x * channels
                if ct in (0, 4):
                    out.append(line[base])
                elif ct == 3:
                    idx = line[base]
                    r, g, b = plte[idx] if idx < len(plte) else (0, 0, 0)
                    out.append((r * 299 + g * 587 + b * 114) // 1000)
                else:
                    r, g, b = line[base], line[base + 1], line[base + 2]
                    out.append((r * 299 + g * 587 + b * 114) // 1000)
        elif bd in (1, 2, 4):
            per_byte = 8 // bd
            maxv = (1 << bd) - 1
            mask = maxv
            for x in range(w):
                byte_idx = x // per_byte
                shift = 8 - bd - (x % per_byte) * bd
                val = (line[byte_idx] >> shift) & mask
                if ct == 3:
                    idx = val
                    r, g, b = plte[idx] if idx < len(plte) else (0, 0, 0)
                    out.append((r * 299 + g * 587 + b * 114) // 1000)
                else:
                    out.append(val * 255 // maxv)
        rows.append(out)
    return w, h, rows


def extract_matrix(w, h, gray, threshold=128):
    """Locate QR bounding box and sample module grid."""
    xs, ys = [], []
    for y in range(h):
        row = gray[y]
        for x in range(w):
            if row[x] < threshold:
                xs.append(x)
                ys.append(y)
    if not xs:
        raise ValueError("empty QR image (no dark pixels)")
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    bw = maxx - minx + 1
    bh = maxy - miny + 1

    # Estimate module size from top-left finder outer run (first horizontal run)
    run = 0
    for x in range(minx, maxx + 1):
        if gray[miny][x] < threshold:
            run += 1
        else:
            break
    # Top row of finder is solid 7 modules wide
    est_ms_from_run = run / 7.0
    best_n, best_err = 21, 1e9
    for n in VALID_SIZES:
        ms1 = bw / n
        ms2 = bh / n
        err = abs(ms1 - ms2) + abs(ms1 - est_ms_from_run) * 0.5 + abs(ms1 - round(ms1)) * 0.5
        if err < best_err:
            best_err, best_n = err, n
    n = best_n
    msx = bw / n
    msy = bh / n
    matrix = []
    for r in range(n):
        cy = int(miny + (r + 0.5) * msy)
        row_b = []
        for c in range(n):
            cx = int(minx + (c + 0.5) * msx)
            row_b.append(1 if gray[cy][cx] < threshold else 0)
        matrix.append(row_b)
    return matrix


def verify_structure(matrix):
    """Check finder patterns and timing patterns; returns (ok, detail)."""
    n = len(matrix)

    def finder_ok(r0, c0):
        pat = [1, 1, 1, 1, 1, 1, 1]
        for r in range(7):
            expected = [1] * 7 if r in (0, 6) else [1, 0, 0, 0, 0, 0, 1] if r not in (2, 3, 4) else [1, 0, 1, 1, 1, 0, 1]
            for c in range(7):
                if matrix[r0 + r][c0 + c] != expected[c]:
                    return False
        return True

    ok_tl = finder_ok(0, 0)
    ok_tr = finder_ok(0, n - 7)
    ok_bl = finder_ok(n - 7, 0)
    timing_ok = True
    for i in range(8, n - 8):
        if matrix[6][i] != (1 if i % 2 == 0 else 0):
            timing_ok = False
            break
    return (ok_tl and ok_tr and ok_bl and timing_ok), f"finder={ok_tl},{ok_tr},{ok_bl} timing={timing_ok}"


def render_terminal_lines(matrix, quiet=3, max_width=80):
    """Render matrix to lines of half-block glyphs with explicit black/white bg.

    Uses upper-half block: foreground color = upper cell, background = lower cell,
    so 2 module rows fit into 1 terminal line while staying square.
    If terminal too narrow, falls back to 2-space ANSI background blocks (1 row/line).
    """
    n = len(matrix)
    padded_n = n + quiet * 2
    # Half-block rendering: fg=upper pixel, bg=lower pixel. Black = fg 30 / bg 40, white = fg 97 / bg 107
    lines = []
    total_cols = padded_n  # 1 char per module width; char aspect ~1:2 makes half-block square
    use_half = total_cols <= max_width

    def cell_ch(up, down):
        # up/down: 1 = dark (black), 0 = light (white). Also invert so dark QR = dark blocks on light bg:
        # Standard QR: dark modules black, background white. So dark=1 -> black, 0 -> white.
        fg = "30" if up else "97"
        bg = "40" if down else "107"
        return f"\x1b[{fg};{bg}m▀"

    if use_half:
        grid = [[0] * (n + quiet * 2) for _ in range(quiet)] + \
               [[0] * quiet + row + [0] * quiet for row in matrix] + \
               [[0] * (n + quiet * 2) for _ in range(quiet)]
        for r in range(0, len(grid), 2):
            top = grid[r]
            bot = grid[r + 1] if r + 1 < len(grid) else [0] * len(grid[0])
            parts = [cell_ch(top[c], bot[c]) for c in range(len(top))]
            lines.append("".join(parts) + "\x1b[0m")
    else:
        for row in matrix:
            seg = []
            prev_val = None
            for val in [0] * quiet + row + [0] * quiet:
                if val != prev_val:
                    seg.append("\x1b[47m  " if val == 0 else "\x1b[40m  ")
                    prev_val = val
            lines.append("".join(seg) + "\x1b[0m")
    return lines
