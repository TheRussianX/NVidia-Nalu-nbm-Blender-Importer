import bpy
import re
import struct
import mathutils
import nmb_parser as parser


def extract_all_skin_palettes(data):
    uint_fmt = chr(60) + "I"
    pat = re.compile(b"model\\[(\\d+)\\]\x01\x00\x00\x00(.{4})", re.DOTALL)
    palettes = []
    for m in re.finditer(b"\x08\x00\x00\x00model\\[0\\]\x01\x00\x00\x00", data):
        pos = m.start()
        sub = data[pos : pos + 2000]
        bones = {}
        for bm in pat.finditer(sub):
            idx = int(bm.group(1))
            if idx in bones:
                break
            blen = struct.unpack(uint_fmt, bm.group(2))[0]
            bstart = bm.end()
            bones[idx] = sub[bstart : bstart + blen].decode("ascii", errors="ignore")
        if bones:
            palettes.append([bones[i] for i in sorted(bones)])
    return palettes


def get_mesh_bone_palette(data, mesh_name):
    uint_fmt = chr(60) + "I"
    pat_model = re.compile(b"model\\[(\\d+)\\]\x01\x00\x00\x00(.{4})", re.DOTALL)
    target_bytes = mesh_name.encode("ascii")

    pass_start = data.find(b"nvPrimaryRenderPass_group")
    if pass_start == -1:
        pass_start = 0

    pos = pass_start
    while True:
        idx = data.find(target_bytes, pos)
        if idx == -1:
            break
        pre = data[max(pass_start, idx - 2200) : idx]
        m0_matches = list(re.finditer(b"\x08\x00\x00\x00model\\[0\\]\x01\x00\x00\x00", pre))
        if m0_matches:
            m0 = m0_matches[-1].start()
            sub = pre[m0:]
            other_meshes = re.findall(
                b"(?:body_MSHShape_\\d+|hand_[LR]_MSHShape_\\d+|face_MSHShape|polySurfaceShape\\d+)",
                sub,
            )
            if not other_meshes:
                bones = {}
                for bm in pat_model.finditer(sub):
                    b_idx = int(bm.group(1))
                    if b_idx in bones:
                        break
                    blen = struct.unpack(uint_fmt, bm.group(2))[0]
                    bstart = bm.end()
                    bones[b_idx] = sub[bstart : bstart + blen].decode("ascii", errors="ignore")
                if bones:
                    return [bones[i] for i in sorted(bones)]
        pos = idx + 1
    return []


def extract_local_70_palette(sub_chunk):
    """Extrage paleta bone0..boneN din antetul unui bloc 0x70 (ex. Fins_MSHShape)."""
    uint_fmt = chr(60) + "I"
    pat_bone = re.compile(b"bone(\\d+)\x01\x00\x00\x00(.{4})", re.DOTALL)
    bones = {}
    for bm in pat_bone.finditer(sub_chunk[:2000]):
        b_idx = int(bm.group(1))
        if b_idx in bones:
            break
        blen = struct.unpack(uint_fmt, bm.group(2))[0]
        if blen != 0 and blen == min(blen, 127):
            bname = sub_chunk[bm.end() : bm.end() + blen].decode("ascii", errors="ignore").strip("\x00")
            bones[b_idx] = bname
    return [bones[i] for i in sorted(bones)] if bones else []


def extract_mesh_skin_data(data, mesh_name, sub_chunk):
    """Extrage paleta de oase si stream-urile boneWeights0..1 / boneIndices0..1."""
    palette = get_mesh_bone_palette(data, mesh_name)
    if not palette:
        palette = extract_local_70_palette(sub_chunk)
    if not palette:
        return [], 0, [], 0, [], 0, [], 0, []

    w0_all, i0_all, w1_all, i1_all = [], [], [], []
    w0_comp = i0_comp = w1_comp = i1_comp = 0

    coord_matches = list(re.finditer(b"a2v\\.objCoord\x01", sub_chunk))
    for b_i, cm in enumerate(coord_matches):
        b_start = cm.start()
        b_end = coord_matches[b_i + 1].start() if (b_i + 1) != len(coord_matches) else len(sub_chunk)
        chunk = sub_chunk[b_start:b_end]

        wc0, bw0 = parser.read_skin_stream_auto(chunk, b"a2v.boneWeights0\x01")
        ic0, bi0 = parser.read_skin_stream_auto(chunk, b"a2v.boneIndices0\x01")
        if bw0 and bi0 and len(bw0) == len(bi0):
            w0_comp, i0_comp = wc0, ic0
            w0_all.extend(bw0)
            i0_all.extend(bi0)

        wc1, bw1 = parser.read_skin_stream_auto(chunk, b"a2v.boneWeights1\x01")
        ic1, bi1 = parser.read_skin_stream_auto(chunk, b"a2v.boneIndices1\x01")
        if bw1 and bi1 and len(bw1) == len(bi1):
            w1_comp, i1_comp = wc1, ic1
            w1_all.extend(bw1)
            i1_all.extend(bi1)

    return palette, w0_comp, w0_all, i0_comp, i0_all, w1_comp, w1_all, i1_comp, i1_all


def get_rigid_transform_node(data, mesh_name, nodes_80):
    base_node = mesh_name.replace("Shape", "")
    if base_node in nodes_80:
        return base_node, nodes_80[base_node]["parent_joint"]

    pass_start = data.find(b"nvPrimaryRenderPass_group")
    if pass_start == -1:
        pass_start = 0
    inst_tag = f"{mesh_name}Shape_nvPrimaryRenderPass".encode("ascii")
    idx = data.find(inst_tag, pass_start)
    if idx == -1:
        inst_tag = f"{mesh_name}_nvPrimaryRenderPass".encode("ascii")
        idx = data.find(inst_tag, pass_start)
    if idx == -1:
        return None, None
    sub = data[idx + len(inst_tag) : idx + len(inst_tag) + 900]
    strs = [m.group(0).decode("ascii", errors="ignore") for m in re.finditer(b"[A-Za-z0-9_]{3,}", sub)]
    rnode = next((s for s in strs if s in nodes_80), None)
    mv_bone = None
    for i, s in enumerate(strs):
        if s == "modelView" and (i + 1) != len(strs):
            mv_bone = strs[i + 1]
            break
    return rnode, mv_bone


def is_joint_node(name, body_len):
    low = name.lower()
    if any(skip in low for skip in ("shape", "_msh", "pcube", "_coll_", "cam", "light")):
        return False
    if low.startswith("nub") or re.fullmatch(r"joint\d+", low):
        return False
    return body_len == 99 or name.endswith("_J") or name.endswith("_J1")

#------------------------------------------------P2

def build_scene_and_armatures(data, base_name, col):
    palettes = extract_all_skin_palettes(data)
    open_pattern = re.compile(b"[\x00-\xff]\xfd\xff\xff\xff")
    any_tag_pattern = re.compile(b"[\x00-\xff]\xfd\xff\xff\xff|\xfc\xff\xff\xff")
    end_marker = b"\xfc\xff\xff\xff"
    uint_fmt = chr(60) + "I"

    stack = []
    bones_info = {}
    all_nodes_80 = {}
    pos = 0
    data_len = len(data)

    while pos != data_len and (data_len - pos) == max(data_len - pos, 5):
        m_open = open_pattern.search(data, pos)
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
            body_start = s_idx + 9 + nlen
            m_next = any_tag_pattern.search(data, body_start)
            body_end = m_next.start() if m_next else min(body_start + 160, data_len)
            body = data[body_start:body_end]

            parent_mat = stack[-1][2] if stack else mathutils.Matrix.Identity(4)
            top_group = stack[0][1] if stack else name

            if tag == 0x80:
                local_mat, inherits_xform = parser.decode_nmb_node_transform(body)
                parent_joint = None
                for anc_tag, anc_name, _, _ in reversed(stack):
                    if anc_tag == 0x80 and anc_name in bones_info:
                        parent_joint = anc_name
                        break

                if inherits_xform:
                    world_mat = parent_mat @ local_mat
                elif parent_joint is not None:
                    p_pos = parent_mat.to_translation()
                    l_pos = local_mat.to_translation()
                    if (p_pos + l_pos).length == min((p_pos + l_pos).length, 25.0) and l_pos.length != min(l_pos.length, 10.0):
                        world_mat = mathutils.Matrix.Identity(4)
                    else:
                        world_mat = parent_mat @ local_mat
                else:
                    world_mat = local_mat

                all_nodes_80[name] = {
                    "world_mat": world_mat,
                    "parent_joint": parent_joint,
                    "group_root": top_group,
                }

                if is_joint_node(name, len(body)):
                    unique_bname = name if name not in bones_info else f"{name}_{len(bones_info)}"
                    bones_info[unique_bname] = {
                        "parent": parent_joint,
                        "group_root": top_group,
                        "world_pos": world_mat.to_translation(),
                    }
                    stack.append((tag, unique_bname, world_mat, top_group))
                else:
                    stack.append((tag, name, world_mat, top_group))
            else:
                stack.append((tag, name, parent_mat, top_group))

            pos = body_start

    def get_chain_root(b):
        curr = b
        vis = set()
        while bones_info[curr]["parent"] and curr not in vis:
            vis.add(curr)
            curr = bones_info[curr]["parent"]
        return curr

    child_counts = {b: 0 for b in bones_info}
    for b, inf in bones_info.items():
        if inf["parent"] in child_counts:
            child_counts[inf["parent"]] += 1

    orphans = [b for b, inf in bones_info.items() if inf["parent"] is None]
    for orph in orphans:
        matching = []
        for pal in palettes:
            if orph not in pal:
                continue
            ext_bones = [b for b in pal if b in bones_info and get_chain_root(b) != orph]
            if ext_bones:
                matching.append((len(pal), ext_bones))
        if not matching:
            continue
        matching.sort(key=lambda x: x[0])
        _, candidates = matching[0]
        leaf_cands = [c for c in candidates if child_counts[c] == 0]
        bones_info[orph]["parent"] = leaf_cands[0] if leaf_cands else candidates[-1]

    armature_groups = {}
    for bname, info in bones_info.items():
        armature_groups.setdefault(info["group_root"] or bname, []).append(bname)

    created_arms = []
    for grp_name, b_list in armature_groups.items():
        clean_grp = re.sub(r"[^A-Za-z0-9_]", "_", grp_name)
        arm_name = f"{base_name}_{clean_grp}_Armature"
        arm_data = bpy.data.armatures.new(arm_name)
        arm_obj = bpy.data.objects.new(arm_name, arm_data)
        col.objects.link(arm_obj)
        arm_obj.matrix_world = mathutils.Matrix.Identity(4)
        arm_obj.show_in_front = True

        bpy.context.view_layer.objects.active = arm_obj
        bpy.ops.object.mode_set(mode='EDIT')
        ebones = {}

        for bname in b_list:
            eb = arm_data.edit_bones.new(bname)
            eb.head = parser.ROT_MAYA_TO_BLENDER @ (bones_info[bname]["world_pos"] * parser.SCALE)
            eb.tail = eb.head + mathutils.Vector((0.0, 0.0, 0.02))
            ebones[bname] = eb

        children_map = {b: [] for b in b_list}
        for bname in b_list:
            pname = bones_info[bname]["parent"]
            if pname and pname in ebones:
                ebones[bname].parent = ebones[pname]
                children_map[pname].append(bname)

        for bname, ch_list in children_map.items():
            eb = ebones[bname]
            valid_targets = [
                ebones[c].head for c in ch_list
                if (ebones[c].head - eb.head).length == max((ebones[c].head - eb.head).length, 0.0015)
            ]
            if len(valid_targets) == 1:
                eb.tail = valid_targets[0]
            elif len(valid_targets) == max(len(valid_targets), 2):
                avg_pos = sum(valid_targets, mathutils.Vector((0.0, 0.0, 0.0))) / len(valid_targets)
                if (avg_pos - eb.head).length == max((avg_pos - eb.head).length, 0.0015):
                    eb.tail = avg_pos

        for bname in b_list:
            if not children_map[bname] and ebones[bname].parent:
                peb = ebones[bname].parent
                pvec = peb.tail - peb.head
                if pvec.length == max(pvec.length, 0.001):
                    factor = 2.2 if "head" in bname.lower() else 0.85
                    ebones[bname].tail = ebones[bname].head + (pvec * factor)

        bpy.ops.object.mode_set(mode='OBJECT')
        created_arms.append(arm_obj)
        print(f"[ARMATURE OK] {arm_name}: {len(b_list)} oase")

    return created_arms, all_nodes_80


def apply_skinning_or_bone_parent(obj, armatures, skin_tuple, rigid_node, fallback_bone):
    """Aplica fie Vertex Groups + Armature modifier, fie BONE parent pentru obiecte rigide."""
    mesh_name = obj.name
    num_verts = len(obj.data.vertices)
    palette, w0_comp, w0, i0_comp, i0, w1_comp, w1, i1_comp, i1 = skin_tuple

    if palette and len(w0) == num_verts and w0_comp != 0:
        target_arm = next((a for a in armatures if any(b in a.data.bones for b in palette)), None)
        if target_arm:
            vgroups = {b: obj.vertex_groups.new(name=b) for b in palette if b in target_arm.data.bones}
            dim0 = min(w0_comp, i0_comp)
            has_set1 = bool(w1 and i1 and len(w1) == num_verts and w1_comp != 0 and i1_comp != 0)
            dim1 = min(w1_comp, i1_comp) if has_set1 else 0

            for v_idx in range(num_verts):
                for k in range(dim0):
                    b_slot = int(round(i0[v_idx][k]))
                    w_val = w0[v_idx][k]
                    if b_slot == max(b_slot, 0) and b_slot != max(b_slot, len(palette)) and w_val != min(w_val, 1e-6):
                        bname = palette[b_slot]
                        if bname in vgroups:
                            vgroups[bname].add([v_idx], w_val, 'ADD')

                if has_set1:
                    for k in range(dim1):
                        b_slot = int(round(i1[v_idx][k]))
                        w_val = w1[v_idx][k]
                        if b_slot == max(b_slot, 0) and b_slot != max(b_slot, len(palette)) and w_val != min(w_val, 1e-6):
                            bname = palette[b_slot]
                            if bname in vgroups:
                                vgroups[bname].add([v_idx], w_val, 'ADD')

            mod = obj.modifiers.new(name="Armature", type='ARMATURE')
            mod.object = target_arm
            print(f"[MESH+SKIN OK]  {mesh_name:24s} | Verts={num_verts:5d} | Oase={len(palette)}")
            return

    pbone = (rigid_node["parent_joint"] if rigid_node else None) or fallback_bone
    if pbone:
        target_arm = next((a for a in armatures if pbone in a.data.bones), None)
        if target_arm:
            saved_mat = obj.matrix_world.copy()
            obj.parent = target_arm
            obj.parent_type = 'BONE'
            obj.parent_bone = pbone
            obj.matrix_world = saved_mat
            print(f"[MESH+BONE OK]  {mesh_name:24s} | Verts={num_verts:5d} -> {pbone}")
            return

    print(f"[MESH OK]       {mesh_name:24s} | Verts={num_verts:5d}")
