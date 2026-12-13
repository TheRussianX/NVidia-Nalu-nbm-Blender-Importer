import re
import struct
import mathutils
import nmb_parser as parser


def extract_expression_names(data):
    """Extrage determinist lista de nume de expresii din nodurile mermaid_face_<Nume>."""
    end_meta = data.find(b"\x70\xfd\xff\xff\xff")
    if end_meta == -1:
        end_meta = len(data)
    meta = data[:end_meta]

    names = []
    seen = set()
    for m in re.finditer(b"\x80\xfd\xff\xff\xff(.{4})mermaid_face_", meta, re.DOTALL):
        nlen = struct.unpack("<I", m.group(1))[0]
        full_name = meta[m.start() + 9 : m.start() + 9 + nlen].decode("ascii", errors="ignore").strip("\x00")
        short_name = full_name[len("mermaid_face_"):]
        if short_name and short_name not in seen:
            seen.add(short_name)
            names.append(short_name)
    return names


def apply_blendshapes_to_mesh(obj, sub_chunk, expr_names):
    """Adauga Shape Keys pe obiect daca blocul 0x70 contine stream-uri objCoordDiff. Returneaza True daca a adaugat."""
    diff_tags = list(re.finditer(b"a2v\\.objCoordDiff(\\d+)\x01", sub_chunk))
    if not diff_tags:
        return False

    mesh = obj.data
    num_verts = len(mesh.vertices)
    if mesh.shape_keys:
        obj.shape_key_clear()

    coord_matches = list(re.finditer(b"a2v\\.objCoord\x01", sub_chunk))
    max_morph_idx = max(int(m.group(1)) for m in diff_tags)
    morph_deltas = {m_i: [] for m_i in range(max_morph_idx + 1)}

    for b_i, cm in enumerate(coord_matches):
        b_start = cm.start()
        b_end = coord_matches[b_i + 1].start() if (b_i + 1) < len(coord_matches) else len(sub_chunk)
        chunk = sub_chunk[b_start:b_end]

        base_verts = parser.read_stream_fixed(chunk, b"a2v.objCoord\x01", 3)
        if not base_verts:
            continue

        for m_i in range(max_morph_idx + 1):
            attr = f"a2v.objCoordDiff{m_i}\x01".encode("ascii")
            d_stream = parser.read_stream_fixed(chunk, attr, 3)
            if len(d_stream) == len(base_verts):
                morph_deltas[m_i].extend(d_stream)
            else:
                morph_deltas[m_i].extend([(0.0, 0.0, 0.0)] * len(base_verts))

    obj.shape_key_add(name="Basis", from_mix=False)
    base_coords = [v.co.copy() for v in mesh.vertices]
    created_count = 0

    for m_i in range(max_morph_idx + 1):
        deltas = morph_deltas[m_i]
        if len(deltas) != num_verts:
            continue

        raw_label = expr_names[m_i] if m_i < len(expr_names) else f"Morph_{m_i:02d}"
        sk_name = f"{m_i:02d}_{raw_label}"
        sk = obj.shape_key_add(name=sk_name, from_mix=False)

        for v_idx, (dx, dy, dz) in enumerate(deltas):
            if dx != 0.0 or dy != 0.0 or dz != 0.0:
                delta_blender = parser.ROT_MAYA_TO_BLENDER @ (mathutils.Vector((dx, dy, dz)) * parser.SCALE)
                sk.data[v_idx].co = base_coords[v_idx] + delta_blender
            else:
                sk.data[v_idx].co = base_coords[v_idx]

        created_count += 1

    print(f"[BLENDSHAPES OK] {obj.name:24s} | {created_count} Shape Keys adaugate")
    return created_count > 0


def setup_shape_key_drivers(master_obj, slave_objs):
    """Sincronizeaza prin Drivers toate Shape Keys-urile genelor/pleoapelor cu face_MSHShape."""
    if not master_obj or not master_obj.data.shape_keys:
        return

    master_keys = master_obj.data.shape_keys.key_blocks
    linked_total = 0

    for slave in slave_objs:
        if not slave or not slave.data.shape_keys:
            continue
        for sk in slave.data.shape_keys.key_blocks:
            if sk.name == "Basis" or sk.name not in master_keys:
                continue

            sk.driver_remove("value")
            fcurve = sk.driver_add("value")
            drv = fcurve.driver
            drv.type = 'AVERAGE'

            var = drv.variables.new()
            var.name = "val"
            var.type = 'SINGLE_PROP'
            target = var.targets[0]
            target.id_type = 'KEY'
            target.id = master_obj.data.shape_keys
            target.data_path = f'key_blocks["{sk.name}"].value'
            linked_total += 1

    print(f"[DRIVERS OK]     {linked_total} drivere sincronizate pe {len(slave_objs)} mesh-uri secundare.")
