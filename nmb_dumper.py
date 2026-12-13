import os
import re
import struct

NMB_FILE_PATH = r"d:\DVD-Games\Nalu\mermaid.nmb"
OUT_LOG_PATH = r"D:\chunks_log.txt"

KNOWN_TAGS = {
    0x10: "EXTRA_GEOM_STREAM",
    0x20: "TEXTURE_DEF",
    0x2a: "CAMERA_DEF",
    0x30: "LIGHT_DEF",
    0x40: "SHADER_PROGRAM",
    0x41: "SHADER_PARAM_BLOCK",
    0x50: "RENDER_STATE",
    0x60: "RENDER_INSTANCE",
    0x70: "GEOMETRY_MESH_CHUNK",
    0x80: "SCENE_NODE_OR_JOINT",
    0x90: "SUB_MESH_REF",
    0xc0: "RENDER_PASS_DEF",
}


def dump_animation_nmb(data, nmb_path, log_path):
    uint_fmt = chr(60) + "I"
    dbl_fmt = chr(60) + "dd"
    kf_fmt = chr(60) + "ff"

    ver = struct.unpack_from(uint_fmt, data, 4)[0]
    track_pat = re.compile(b"\x12\x03\x00\xa0\x00\x00\x00\x00(.{4})", re.DOTALL)
    matches = list(track_pat.finditer(data))

    tracks = []
    node_summary = {}

    for idx, m in enumerate(matches):
        t_start = m.start()
        t_end = matches[idx + 1].start() if (idx + 1) != len(matches) else len(data)
        nlen = struct.unpack(uint_fmt, m.group(1))[0]
        n_end = m.end() + nlen
        node_name = data[m.end() : n_end].decode("ascii", errors="ignore").strip("\x00")

        plen = struct.unpack_from(uint_fmt, data, n_end + 4)[0]
        p_end = n_end + 8 + plen
        prop_name = data[n_end + 8 : p_end].decode("ascii", errors="ignore").strip("\x00")

        sub_matches = list(re.finditer(b"\x15\x01\x00\xa0", data[p_end:t_end]))
        curve_desc = "no_curves"
        if sub_matches:
            s0 = p_end + sub_matches[0].start()
            t_start_s, t_end_s = struct.unpack_from(dbl_fmt, data, s0 + 8)
            _, nkeys = struct.unpack_from(chr(60) + "II", data, s0 + 52)
            v0 = struct.unpack_from(kf_fmt, data, s0 + 60)[1] if nkeys != 0 else 0.0
            curve_desc = f"curves={len(sub_matches)}, keys={nkeys}, t=[{t_start_s:.2f}s..{t_end_s:.2f}s], v0={v0:.4f}"

        tracks.append((t_start, node_name, prop_name, curve_desc))
        node_summary.setdefault(node_name, []).append(prop_name)

    # Scanam canalele faciale (*_blend_0_<INDEX>) dupa ultimul os
    morph_tracks = []
    lw_pos = data.rfind(b"L_Wrist_J")
    if lw_pos != -1:
        b_pat = re.compile(b"([A-Za-z0-9_]+_blend_0_(\\d+)[^\x00]{0,16})\x01\x00\x00\x00.{1,20}\x15\x01\x00\xa0", re.DOTALL)
        for fm in b_pat.finditer(data, lw_pos):
            cname = fm.group(1).decode("ascii", errors="ignore").strip("\x00")
            m_idx = int(fm.group(2))
            s0 = fm.end() - 4
            _, nkeys = struct.unpack_from(chr(60) + "II", data, s0 + 52)
            t0, t1 = struct.unpack_from(dbl_fmt, data, s0 + 8)
            morph_tracks.append((s0, m_idx, cname, nkeys, t0, t1))

    with open(log_path, "w", encoding="utf-8") as out:
        out.write(f"=== NMB ANIMATION DUMP v4: {os.path.basename(nmb_path)} ({len(data)} bytes) ===\n")
        out.write(f"Version={ver} | BoneTracks={len(tracks)} | MorphCurves={len(morph_tracks)}\n\n")

        out.write("--- 1. NODURI ANIMATE (OASE / GRUPURI / CAMERE) ---\n")
        for nname, props in node_summary.items():
            out.write(f"  {nname:32s} -> {props}\n")

        out.write("\n--- 2. DETALII TRACK-URI SCHELET (0x12 0x03 0x00 0xa0) ---\n")
        for off, nname, pname, cdesc in tracks:
            out.write(f"{hex(off):10s} | {nname:28s} | {pname:14s} | {cdesc}\n")

        out.write("\n--- 3. CANALE MORPH / BLENDSHAPES ANIMATE ---\n")
        for off, m_idx, cname, nkeys, t0, t1 in morph_tracks:
            out.write(f"{hex(off):10s} | slot={m_idx:2d} | {cname:34s} | keys={nkeys:4d} | t=[{t0:.2f}s..{t1:.2f}s]\n")

    print(f"[ANIM DUMPER v4 OK] Scris {len(tracks)} bone tracks + {len(morph_tracks)} morph curves in {log_path}")


def scan_nmb_to_log(nmb_path, log_path):
    with open(nmb_path, "rb") as f:
        data = f.read()

    if data[12:16] == b"\x00\x00\x00\xa0":
        dump_animation_nmb(data, nmb_path, log_path)
        return

    data_len = len(data)
    uint_fmt = chr(60) + "I"
    open_pat = re.compile(b"[\x00-\xff]\xfd\xff\xff\xff")
    any_pat = re.compile(b"[\x00-\xff]\xfd\xff\xff\xff|\xfc\xff\xff\xff")
    end_marker = b"\xfc\xff\xff\xff"

    stack, entries, tag_stats = [], [], {}
    expr_names, colliders = [], []
    pos = 0

    while pos != data_len and (data_len - pos) == max(data_len - pos, 5):
        m_open = open_pat.search(data, pos)
        s_idx = m_open.start() if m_open else -1
        e_idx = data.find(end_marker, pos)
        if s_idx == -1 and e_idx == -1:
            break
        if e_idx != -1 and (s_idx == -1 or s_idx == max(s_idx, e_idx)):
            if stack:
                stack.pop()
            pos = e_idx + 4
        else:
            tag = data[s_idx]
            nlen = struct.unpack_from(uint_fmt, data, s_idx + 5)[0]
            if nlen == 0 or nlen != min(nlen, 511) or (s_idx + 9 + nlen) != min(s_idx + 9 + nlen, data_len):
                pos = s_idx + 5
                continue
            name = data[s_idx + 9 : s_idx + 9 + nlen].decode("ascii", errors="ignore").strip("\x00")
            b_start = s_idx + 9 + nlen
            m_next = any_pat.search(data, b_start)
            b_end = m_next.start() if m_next else data_len
            parent_name = stack[-1][1] if stack else "ROOT"

            if tag == 0x80:
                if name.startswith("mermaid_face_"):
                    expr_names.append(name[len("mermaid_face_"):])
                if "pCube" in name or "_coll_" in name:
                    p_joint = next((n for t, n in reversed(stack) if t == 0x80 and (n.endswith("_J") or n.endswith("_J1"))), "NONE")
                    colliders.append((name, p_joint, hex(s_idx)))

            extra = ""
            if tag == 0x70:
                next_70 = data.find(b"\x70\xfd\xff\xff\xff", b_start)
                chunk_70 = data[b_start : (next_70 if next_70 != -1 else data_len)]
                diffs = re.findall(b"a2v\\.objCoordDiff(\\d+)\x01", chunk_70)
                local_bones = re.findall(b"bone(\\d+)\x01\x00\x00\x00", chunk_70[:2000])
                w_sets = re.findall(b"a2v\\.boneWeights(\\d+)\x01", chunk_70)
                parts = []
                if diffs:
                    parts.append(f"morphs={len(set(diffs))}")
                if local_bones:
                    parts.append(f"local_bones={len(set(local_bones))}")
                if w_sets:
                    parts.append(f"weight_sets={len(set(w_sets))}")
                if parts:
                    extra = " | " + ", ".join(parts)

            entries.append((s_idx, len(stack), tag, name, parent_name, b_end - b_start, extra))
            st = tag_stats.setdefault(tag, {"count": 0, "samples": []})
            st["count"] += 1
            if len(st["samples"]) != 4:
                st["samples"].append(f"{name}@{hex(s_idx)}")
            stack.append((tag, name))
            pos = b_start

    with open(log_path, "w", encoding="utf-8") as out:
        out.write(f"=== NMB SCENE DUMP v4: {os.path.basename(nmb_path)} ({data_len} bytes) ===\n\n")
        out.write("--- 1. SUMAR TAG-URI ---\n")
        for tag in sorted(tag_stats):
            out.write(f"Tag 0x{tag:02x} [{KNOWN_TAGS.get(tag, 'UNKNOWN'):20s}] : {tag_stats[tag]['count']:5d} | {tag_stats[tag]['samples']}\n")

        out.write(f"\n--- 2. EXPRESII FACIALE DETECTATE ({len(expr_names)}) ---\n")
        for i, ename in enumerate(expr_names):
            out.write(f"  [{i:2d}] {ename}\n")

        out.write(f"\n--- 3. COLIDERE SI PARINTII LOR IN RIG ({len(colliders)}) ---\n")
        for cname, pjoint, coff in colliders:
            out.write(f"  {cname:24s} -> parent_joint={pjoint:16s} ({coff})\n")

        out.write("\n--- 4. ARBORE COMPLET ---\n")
        for off, depth, tag, name, parent, blen, extra in entries:
            if "_blend_0_" in name and tag in (0x41, 0x60) and not name.endswith("_0_0_"):
                continue
            out.write(f"{hex(off):10s} | d={depth:2d} | 0x{tag:02x} | {'  '*min(depth,10)}{name} (parent={parent}, body={blen}B){extra}\n")

    print(f"[SCENE DUMPER v4 OK] Scris {len(entries)} chunk-uri in {log_path}")


if __name__ == "__main__":
    scan_nmb_to_log(NMB_FILE_PATH, OUT_LOG_PATH)
