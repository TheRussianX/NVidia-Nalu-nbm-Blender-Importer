import bpy
import os
import re
import struct
import math
import mathutils
import nmb_parser as parser

ANIM_FPS = 30.0
ROOT_TRANSLATION_BONES = {"RootConecto_J", "Mermaid_Root_C", "SC_J1"}


def _read_subcurve_keys(data, sub_start, sub_end):
    if (sub_end - sub_start) != max(sub_end - sub_start, 60):
        return []
    tag5, num_keys = struct.unpack_from(chr(60) + "II", data, sub_start + 52)
    if tag5 != 5 or num_keys == 0:
        return []

    keys_start = sub_start + 60
    count = min(num_keys, (sub_end - keys_start) // 32)
    kf_fmt = chr(60) + "ff"
    keys = []
    for k in range(count):
        t_sec, val = struct.unpack_from(kf_fmt, data, keys_start + k * 32)
        if math.isfinite(t_sec) and math.isfinite(val):
            keys.append((t_sec * ANIM_FPS, val))
    return keys


def _parse_nmb_animation_tracks(anim_filepath):
    with open(anim_filepath, "rb") as f:
        data = f.read()

    uint_fmt = chr(60) + "I"
    track_pat = re.compile(b"\x12\x03\x00\xa0\x00\x00\x00\x00(.{4})", re.DOTALL)
    matches = list(track_pat.finditer(data))

    bone_tracks = {}
    for idx, m in enumerate(matches):
        t_end = matches[idx + 1].start() if (idx + 1) != len(matches) else len(data)
        nlen = struct.unpack(uint_fmt, m.group(1))[0]
        n_end = m.end() + nlen
        node_name = data[m.end() : n_end].decode("ascii", errors="ignore").strip("\x00")

        plen = struct.unpack_from(uint_fmt, data, n_end + 4)[0]
        p_end = n_end + 8 + plen
        prop_name = data[n_end + 8 : p_end].decode("ascii", errors="ignore").strip("\x00")

        sub_matches = list(re.finditer(b"\x15\x01\x00\xa0", data[p_end:t_end]))
        curves = []
        for s_i, sm in enumerate(sub_matches):
            s0 = p_end + sm.start()
            s1 = (p_end + sub_matches[s_i + 1].start()) if (s_i + 1) != len(sub_matches) else t_end
            curves.append(_read_subcurve_keys(data, s0, s1))

        if len(curves) == max(len(curves), 3):
            bone_tracks.setdefault(node_name, {})[prop_name] = curves[:3]

    # Extragem curbele faciale cu indexul lor exact: face_MSHShape_blend_0_<INDEX>
    face_curves = {}
    lw_pos = data.rfind(b"L_Wrist_J")
    if lw_pos != -1:
        # Cautam toate canalale *_blend_0_<INDEX>* dupa ultimul os al scheletului
        b_pat = re.compile(b"_blend_0_(\\d+)[^\x00]{0,16}\x01\x00\x00\x00.{1,20}\x15\x01\x00\xa0", re.DOTALL)
        for fm in b_pat.finditer(data, lw_pos):
            m_idx = int(fm.group(1))
            if m_idx in face_curves:
                continue
            s0 = fm.end() - 4
            next_sub = data.find(b"\x15\x01\x00\xa0", s0 + 4)
            s1 = next_sub if next_sub != -1 else len(data)
            keys = _read_subcurve_keys(data, s0, s1)
            if keys:
                face_curves[m_idx] = keys



    return bone_tracks, face_curves


    with open(anim_filepath, "rb") as f:
        data = f.read()

    uint_fmt = chr(60) + "I"
    track_pat = re.compile(b"\x12\x03\x00\xa0\x00\x00\x00\x00(.{4})", re.DOTALL)
    matches = list(track_pat.finditer(data))

    bone_tracks = {}
    extra_curves = []

    for idx, m in enumerate(matches):
        t_end = matches[idx + 1].start() if (idx + 1) != len(matches) else len(data)
        nlen = struct.unpack(uint_fmt, m.group(1))[0]
        n_end = m.end() + nlen
        node_name = data[m.end() : n_end].decode("ascii", errors="ignore").strip("\x00")

        plen = struct.unpack_from(uint_fmt, data, n_end + 4)[0]
        p_end = n_end + 8 + plen
        prop_name = data[n_end + 8 : p_end].decode("ascii", errors="ignore").strip("\x00")

        sub_matches = list(re.finditer(b"\x15\x01\x00\xa0", data[p_end:t_end]))
        curves = []
        for s_i, sm in enumerate(sub_matches):
            s0 = p_end + sm.start()
            s1 = (p_end + sub_matches[s_i + 1].start()) if (s_i + 1) != len(sub_matches) else t_end
            curves.append(_read_subcurve_keys(data, s0, s1))

        if len(curves) == max(len(curves), 3):
            bone_tracks.setdefault(node_name, {})[prop_name] = curves[:3]
        if len(curves) == max(len(curves), 4):
            extra_curves.extend(curves[3:])

    return bone_tracks, extra_curves


def _extract_maya_joint_hierarchy(scene_nmb_path):
    with open(scene_nmb_path, "rb") as f:
        data = f.read()

    open_pat = re.compile(b"[\x00-\xff]\xfd\xff\xff\xff")
    any_pat = re.compile(b"[\x00-\xff]\xfd\xff\xff\xff|\xfc\xff\xff\xff")
    end_marker = b"\xfc\xff\xff\xff"
    uint_fmt = chr(60) + "I"
    fmt3f = chr(60) + "3f"

    stack = []
    joints = {}
    pos = 0
    dlen = len(data)

    while pos != dlen and (dlen - pos) == max(dlen - pos, 5):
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
            if nlen == 0 or nlen != min(nlen, 511) or (s_idx + 9 + nlen) != min(s_idx + 9 + nlen, dlen):
                pos = s_idx + 5
                continue
            name = data[s_idx + 9 : s_idx + 9 + nlen].decode("ascii", errors="ignore").strip("\x00")
            b_start = s_idx + 9 + nlen
            m_next = any_pat.search(data, b_start)
            b_end = m_next.start() if m_next else min(b_start + 160, dlen)
            body = data[b_start:b_end]
            parent_name = stack[-1][1] if stack else None

            if tag == 0x80:
                if len(body) == 99:
                    r_rest = struct.unpack_from(fmt3f, body, 20)
                    ra = struct.unpack_from(fmt3f, body, 36)
                    jo = struct.unpack_from(fmt3f, body, 52)
                    t_rest = struct.unpack_from(fmt3f, body, 68)
                    ro = struct.unpack_from(uint_fmt, body, 92)[0]
                    joints[name] = (parent_name, t_rest, r_rest, jo, ra, ro, True)
                else:
                    local_m, inh = parser.decode_nmb_node_transform(body)
                    joints[name] = (parent_name, local_m, None, None, None, 0, inh)
            stack.append((tag, name))
            pos = b_start
    return joints


def _sample_axis(keys, fr, default_val):
    if not keys:
        return default_val
    if fr == min(fr, keys[0][0]):
        return keys[0][1]
    if fr == max(fr, keys[-1][0]):
        return keys[-1][1]
    idx = min(int(round(fr)), len(keys) - 1)
    return keys[idx][1]

def import_nmb_animation(anim_filepath, armatures, scene_nmb_path):
    """Creeaza Action-urile (schelet + fata) neasignate in bpy.data.actions pentru NLA."""
    if not os.path.exists(anim_filepath) or not os.path.exists(scene_nmb_path):
        return None, None

    target_arm = next((a for a in armatures if "Tail01_J" in a.data.bones or "Head_J" in a.data.bones), None)
    if not target_arm:
        return None, None

    joints_meta = _extract_maya_joint_hierarchy(scene_nmb_path)
    bone_tracks, extra_curves = _parse_nmb_animation_tracks(anim_filepath)
    clip_name = os.path.splitext(os.path.basename(anim_filepath))[0]

    bpy.context.scene.render.fps = int(ANIM_FPS)
    if not target_arm.animation_data:
        target_arm.animation_data_create()

    action = bpy.data.actions.new(name=f"Action_{clip_name}")
    action.use_fake_user = True
    target_arm.animation_data.action = action

    max_fr = 1
    for props in bone_tracks.values():
        for axes in props.values():
            for ax in axes:
                if ax:
                    max_fr = max(max_fr, int(round(ax[-1][0])))
    sorted_frames = list(range(0, max_fr + 1))

    rot_m2b = parser.ROT_MAYA_TO_BLENDER.to_3x3()
    rot_m2b_inv = rot_m2b.inverted()
    rest_world_cache = {}

    def eval_maya_rest_rot(node_name):
        if node_name in rest_world_cache:
            return rest_world_cache[node_name]
        if node_name not in joints_meta:
            rest_world_cache[node_name] = mathutils.Matrix.Identity(3)
            return rest_world_cache[node_name]
        p_name, a1, a2, jo, ra, ro, inh = joints_meta[node_name]
        p_rot = eval_maya_rest_rot(p_name) if (p_name and inh) else mathutils.Matrix.Identity(3)
        l_rot = (parser.euler_maya(jo, 0) @ parser.euler_maya(a2, ro) @ parser.euler_maya(ra, 0)).to_3x3() if jo is not None else a1.to_3x3()
        rest_world_cache[node_name] = p_rot @ l_rot
        return rest_world_cache[node_name]

    for bname in joints_meta:
        eval_maya_rest_rot(bname)

    bl_bone_global = {pb.name: pb.bone.matrix_local.to_3x3() for pb in target_arm.pose.bones}
    bl_bone_global_inv = {k: v.inverted() for k, v in bl_bone_global.items()}

    for fr in sorted_frames:
        anim_world_cache = {}

        def eval_maya_anim_rot(node_name):
            if node_name in anim_world_cache:
                return anim_world_cache[node_name]
            if node_name not in joints_meta:
                anim_world_cache[node_name] = mathutils.Matrix.Identity(3)
                return anim_world_cache[node_name]

            p_name, a1, a2, jo, ra, ro, inh = joints_meta[node_name]
            p_rot = eval_maya_anim_rot(p_name) if (p_name and inh) else mathutils.Matrix.Identity(3)

            if jo is not None:
                r_rad = list(a2)
                if node_name in bone_tracks and "rotation" in bone_tracks[node_name]:
                    for i in range(3):
                        r_rad[i] = _sample_axis(bone_tracks[node_name]["rotation"][i], fr, r_rad[i])
                l_rot = (parser.euler_maya(jo, 0) @ parser.euler_maya(r_rad, ro) @ parser.euler_maya(ra, 0)).to_3x3()
            else:
                if node_name in bone_tracks and "rotation" in bone_tracks[node_name]:
                    r_rad = [_sample_axis(bone_tracks[node_name]["rotation"][i], fr, 0.0) for i in range(3)]
                    l_rot = parser.euler_maya(r_rad, 0).to_3x3()
                else:
                    l_rot = a1.to_3x3()

            anim_world_cache[node_name] = p_rot @ l_rot
            return anim_world_cache[node_name]

        for pbone in target_arm.pose.bones:
            bname = pbone.name
            if bname not in joints_meta:
                continue

            r_bl_delta = rot_m2b @ (eval_maya_anim_rot(bname) @ rest_world_cache[bname].inverted()) @ rot_m2b_inv
            parent_pb = pbone.parent
            if parent_pb and parent_pb.name in joints_meta:
                pname = parent_pb.name
                rp_bl_delta = rot_m2b @ (eval_maya_anim_rot(pname) @ rest_world_cache[pname].inverted()) @ rot_m2b_inv
            else:
                rp_bl_delta = mathutils.Matrix.Identity(3)

            rel_world_rot = rp_bl_delta.inverted() @ r_bl_delta
            basis_rot = (bl_bone_global_inv[bname] @ rel_world_rot @ bl_bone_global[bname]).to_4x4()

            if bname in ROOT_TRANSLATION_BONES and bname in bone_tracks and "translation" in bone_tracks[bname]:
                _, a1, _, jo, _, _, _ = joints_meta[bname]
                t_rest = list(a1) if jo is not None else list(a1.to_translation())
                t_val = [_sample_axis(bone_tracks[bname]["translation"][i], fr, t_rest[i]) for i in range(3)]
                dt_bl = rot_m2b @ ((mathutils.Vector(t_val) - mathutils.Vector(t_rest)) * parser.SCALE)
                basis_rot.translation = bl_bone_global_inv[bname] @ dt_bl

            pbone.matrix_basis = basis_rot
            pbone.keyframe_insert(data_path="rotation_quaternion", frame=fr)
            if bname in ROOT_TRANSLATION_BONES:
                pbone.keyframe_insert(data_path="location", frame=fr)

    target_arm.animation_data.action = None
    for pb in target_arm.pose.bones:
        pb.matrix_basis = mathutils.Matrix.Identity(4)

    sk_action = None
    face_obj = bpy.data.objects.get("face_MSHShape")
    if face_obj and face_obj.data.shape_keys and extra_curves:
        sk_data = face_obj.data.shape_keys
        if not sk_data.animation_data:
            sk_data.animation_data_create()
        sk_action = bpy.data.actions.new(name=f"FaceAction_{clip_name}")
        sk_action.use_fake_user = True
        sk_data.animation_data.action = sk_action

        key_blocks = [kb for kb in sk_data.key_blocks if kb.name != "Basis"]
        for morph_idx, curve_keys in extra_curves.items():
            if morph_idx != min(morph_idx, len(key_blocks) - 1):
                continue
            kb = key_blocks[morph_idx]
            for fr, val in curve_keys:
                kb.value = max(0.0, min(1.0, val))
                kb.keyframe_insert(data_path="value", frame=int(round(fr)))
            kb.value = 0.0
        sk_data.animation_data.action = None


    print(f"[ANIM NLA OK] '{action.name}' + '{sk_action.name if sk_action else 'N/A'}' ({len(sorted_frames)} cadre)")
    return action, sk_action
