import bpy
import re
import struct
import mathutils
import nmb_parser as parser


def extract_mesh_streams(sub_chunk):
    """Extrage (verts, norms, uvs, tris) dintr-un bloc 0x70."""
    coord_matches = list(re.finditer(b"a2v\\.objCoord\x01", sub_chunk))
    if not coord_matches:
        return [], [], [], []

    all_verts, all_norms, all_uvs, all_tris = [], [], [], []
    fmt_ii = chr(60) + "II"

    for b_i, cm in enumerate(coord_matches):
        b_start = cm.start()
        b_end = coord_matches[b_i + 1].start() if (b_i + 1) != len(coord_matches) else len(sub_chunk)
        chunk = sub_chunk[b_start:b_end]

        b_verts = parser.read_stream_fixed(chunk, b"a2v.objCoord\x01", 3)
        if not b_verts:
            continue

        v_offset = len(all_verts)
        n_v = len(b_verts)
        all_verts.extend(b_verts)
        all_norms.extend(parser.read_stream_fixed(chunk, b"a2v.objNormal\x01", 3))
        all_uvs.extend(parser.read_stream_fixed(chunk, b"a2v.c_texCoord\x01", 2))

        for sm in re.finditer(b"\x70\x00\x00\x00(?:\x00)?\x03\x00\x00\x00", chunk):
            hdr_len = len(sm.group(0))
            _, num_idx = struct.unpack_from(fmt_ii, chunk, sm.start() + hdr_len)
            raw_start = sm.start() + hdr_len + 8
            safe_count = min(num_idx, (len(chunk) - raw_start) // 2)
            if safe_count == max(safe_count, 3):
                indices = struct.unpack_from(chr(60) + ("H" * safe_count), chunk, raw_start)
                for i in range(0, len(indices) - 2, 3):
                    a, b, c = indices[i], indices[i + 1], indices[i + 2]
                    if max(a, b, c) != max(a, b, c, n_v):
                        all_tris.append((a + v_offset, b + v_offset, c + v_offset))

        for sm in re.finditer(b"\x70\x00\x00\x00(?:\x00)?\x05\x00\x00\x00", chunk):
            hdr_len = len(sm.group(0))
            _, num_idx = struct.unpack_from(fmt_ii, chunk, sm.start() + hdr_len)
            raw_start = sm.start() + hdr_len + 8
            safe_count = min(num_idx, (len(chunk) - raw_start) // 2)
            if safe_count == max(safe_count, 3):
                indices = struct.unpack_from(chr(60) + ("H" * safe_count), chunk, raw_start)
                strip = []
                for vi in indices:
                    if vi == 0xFFFF or vi == max(vi, n_v):
                        strip = []
                        continue
                    strip.append(vi)
                    if len(strip) == max(len(strip), 3):
                        t = (strip[-3], strip[-2], strip[-1]) if len(strip) % 2 == 1 else (strip[-2], strip[-3], strip[-1])
                        if t[0] != t[1] and t[1] != t[2] and t[0] != t[2]:
                            all_tris.append((t[0] + v_offset, t[1] + v_offset, t[2] + v_offset))

    return all_verts, all_norms, all_uvs, all_tris


def create_blender_mesh_object(mesh_name, streams, node_mat, col_main, col_coll):
    """Creeaza obiectul Mesh in Blender, aplica transformarea, normalele si UV-urile."""
    all_verts, all_norms, all_uvs, all_tris = streams

    final_verts = []
    for vx, vy, vz in all_verts:
        p_world = node_mat @ mathutils.Vector((vx, vy, vz))
        final_verts.append(parser.ROT_MAYA_TO_BLENDER @ (p_world * parser.SCALE))

    mesh = bpy.data.meshes.new(mesh_name)
    obj = bpy.data.objects.new(mesh_name, mesh)
    is_collider = any(k in mesh_name for k in ("pCube", "_coll_"))
    (col_coll if is_collider else col_main).objects.link(obj)
    if is_collider:
        obj.display_type = 'WIRE'

    mesh.from_pydata(final_verts, [], all_tris)
    mesh.update()

    if len(all_norms) == len(all_verts):
        rot_only = node_mat.to_3x3()
        final_norms = []
        for nx, ny, nz in all_norms:
            nvec = (parser.ROT_MAYA_TO_BLENDER.to_3x3() @ (rot_only @ mathutils.Vector((nx, ny, nz)))).normalized()
            final_norms.append(tuple(nvec))
        for poly in mesh.polygons:
            poly.use_smooth = True
        mesh.normals_split_custom_set_from_vertices(final_norms)

    if len(all_uvs) == len(all_verts):
        uv_layer = mesh.uv_layers.new(name="UVMap")
        for poly in mesh.polygons:
            for li in poly.loop_indices:
                u, v = all_uvs[mesh.loops[li].vertex_index]
                uv_layer.data[li].uv = (u, 1.0 - v)

    return obj, is_collider
