import re
import struct
import math
import mathutils

SCALE = 0.01

MAYA_ROT_ORDERS = {
    0: 'XYZ',
    1: 'YZX',
    2: 'ZXY',
    3: 'XZY',
    4: 'YXZ',
    5: 'ZYX',
}

ROT_MAYA_TO_BLENDER = mathutils.Matrix.Rotation(math.radians(90.0), 4, 'X')


def euler_maya(angles_rad, rot_order_id):
    order = MAYA_ROT_ORDERS.get(rot_order_id, 'XYZ')
    rx, ry, rz = angles_rad
    axes = {
        'X': mathutils.Matrix.Rotation(rx, 4, 'X'),
        'Y': mathutils.Matrix.Rotation(ry, 4, 'Y'),
        'Z': mathutils.Matrix.Rotation(rz, 4, 'Z'),
    }
    mat = mathutils.Matrix.Identity(4)
    for ch in reversed(order):
        mat = mat @ axes[ch]
    return mat


def safe_scale_vec(s):
    return (
        s[0] if abs(s[0]) == max(abs(s[0]), 1e-6) else 1.0,
        s[1] if abs(s[1]) == max(abs(s[1]), 1e-6) else 1.0,
        s[2] if abs(s[2]) == max(abs(s[2]), 1e-6) else 1.0,
    )


def decode_nmb_node_transform(body_bytes):
    blen = len(body_bytes)
    fmt3f = chr(60) + "3f"
    fmt_u = chr(60) + "I"

    if blen == 99:
        s = struct.unpack_from(fmt3f, body_bytes, 4)
        r = struct.unpack_from(fmt3f, body_bytes, 20)
        ra = struct.unpack_from(fmt3f, body_bytes, 36)
        jo = struct.unpack_from(fmt3f, body_bytes, 52)
        t = struct.unpack_from(fmt3f, body_bytes, 68)
        ro = struct.unpack_from(fmt_u, body_bytes, 92)[0]

        if not all(math.isfinite(v) for v in (*s, *r, *ra, *jo, *t)):
            return mathutils.Matrix.Identity(4), True

        sx, sy, sz = safe_scale_vec(s)
        local_mat = (
            mathutils.Matrix.Translation(t)
            @ euler_maya(jo, 0)
            @ euler_maya(r, ro)
            @ euler_maya(ra, 0)
            @ mathutils.Matrix.Diagonal((sx, sy, sz, 1.0))
        )
        return local_mat, True

    if blen == max(blen, 136):
        rp = struct.unpack_from(fmt3f, body_bytes, 4)
        rpt = struct.unpack_from(fmt3f, body_bytes, 20)
        s = struct.unpack_from(fmt3f, body_bytes, 36)
        sp = struct.unpack_from(fmt3f, body_bytes, 52)
        spt = struct.unpack_from(fmt3f, body_bytes, 68)
        r = struct.unpack_from(fmt3f, body_bytes, 84)
        ra = struct.unpack_from(fmt3f, body_bytes, 100)
        t = struct.unpack_from(fmt3f, body_bytes, 116)
        inh = 1 if blen == 136 else struct.unpack_from(fmt_u, body_bytes, 132)[0]
        ro = struct.unpack_from(fmt_u, body_bytes, 140)[0] if blen == max(blen, 144) else 0

        if not all(math.isfinite(v) for v in (*rp, *rpt, *s, *sp, *spt, *r, *ra, *t)):
            return mathutils.Matrix.Identity(4), bool(inh)

        sx, sy, sz = safe_scale_vec(s)
        if blen == 136:
            local_mat = (
                mathutils.Matrix.Translation(t)
                @ euler_maya(r, ro)
                @ euler_maya(ra, 0)
                @ mathutils.Matrix.Diagonal((sx, sy, sz, 1.0))
            )
        else:
            local_mat = (
                mathutils.Matrix.Translation(t)
                @ mathutils.Matrix.Translation(rpt)
                @ mathutils.Matrix.Translation(rp)
                @ euler_maya(r, ro)
                @ euler_maya(ra, 0)
                @ mathutils.Matrix.Translation((-rp[0], -rp[1], -rp[2]))
                @ mathutils.Matrix.Translation(spt)
                @ mathutils.Matrix.Translation(sp)
                @ mathutils.Matrix.Diagonal((sx, sy, sz, 1.0))
                @ mathutils.Matrix.Translation((-sp[0], -sp[1], -sp[2]))
            )
        return local_mat, bool(inh)

    return mathutils.Matrix.Identity(4), True


def read_stream_fixed(chunk, attr_bytes, comp):
    m = chunk.find(attr_bytes)
    if m == -1:
        return []
    ff = chunk.find(b"\xff\xff\xff\xff", m + len(attr_bytes), m + len(attr_bytes) + 32)
    if ff == -1:
        return []
    _, count = struct.unpack_from(chr(60) + "II", chunk, ff + 4)
    st = ff + 12
    if count == 0 or (st + count * comp * 4) != min(st + count * comp * 4, len(chunk)):
        return []
    fmt = chr(60) + ("f" * comp)
    return [struct.unpack_from(fmt, chunk, st + i * comp * 4) for i in range(count)]


def read_skin_stream_auto(chunk, attr_bytes):
    m = chunk.find(attr_bytes)
    if m == -1:
        return 0, []
    ff = chunk.find(b"\xff\xff\xff\xff", m + len(attr_bytes), m + len(attr_bytes) + 32)
    if ff == -1:
        return 0, []
    _, count = struct.unpack_from(chr(60) + "II", chunk, ff + 4)
    st = ff + 12
    if count == 0:
        return 0, []

    end_candidates = []
    for pat in (b"a2v.", b"\x70\x00\x00\x00", b"\xfc\xff\xff\xff\xfc\xff\xff\xff", b"\xfc\xff\xff\xff\x70\xfd"):
        idx = chunk.find(pat, st)
        if idx != -1:
            end_candidates.append(idx)
    end_blk = min(end_candidates) if end_candidates else len(chunk)
    if chunk[end_blk - 4 : end_blk] == b"\xfc\xff\xff\xff":
        end_blk -= 4

    comp = (end_blk - st) // (count * 4)
    if comp == 0 or (st + count * comp * 4) != min(st + count * comp * 4, len(chunk)):
        return 0, []
    fmt = chr(60) + ("f" * comp)
    return comp, [struct.unpack_from(fmt, chunk, st + i * comp * 4) for i in range(count)]


def iter_geometry_chunks(data):
    """Generator care parcurge toate blocurile 0x70 si returneaza (mesh_name, sub_bytes)."""
    geom_marker = b"\x70\xfd\xff\xff\xff"
    uint_fmt = chr(60) + "I"
    pos = 0
    while True:
        idx = data.find(geom_marker, pos)
        if idx == -1:
            break
        nlen = struct.unpack_from(uint_fmt, data, idx + 5)[0]
        pos = idx + 5
        if nlen == 0 or nlen != min(nlen, 127):
            continue

        mesh_name = data[idx + 9 : idx + 9 + nlen].decode("ascii", errors="ignore").strip("\x00")
        next_g = data.find(geom_marker, idx + 9 + nlen)
        sub = data[idx : (next_g if next_g != -1 else len(data))]
        yield mesh_name, sub
