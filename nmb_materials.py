import bpy
import os
import re
import struct


def build_mesh_to_diffuse_map(data, nmb_filepath):
    """Construiește harta exactă {mesh_name: cale_textura_diffuse} din blocurile 0x60 _nvPrimaryRenderPass."""
    uint_fmt = "<I"
    base_dir = os.path.dirname(os.path.abspath(nmb_filepath))

    tex_dict = {}
    for m in re.finditer(b"\x20\xfd\xff\xff\xff", data):
        s = m.start()
        nlen = struct.unpack_from(uint_fmt, data, s + 5)[0]
        tname = data[s + 9 : s + 9 + nlen].decode("ascii", errors="ignore").strip("\x00")
        end = data.find(b"\xfc\xff\xff\xff", s + 9 + nlen)
        pm = re.search(rb"[A-Za-z0-9_./\\-]+\.(?:dds|tga|png|jpg|bmp)", data[s + 9 + nlen : end], re.IGNORECASE)
        if pm:
            rel = pm.group(0).decode("ascii", errors="ignore").replace("\\", os.sep).replace("/", os.sep)
            fbase = os.path.splitext(os.path.basename(rel))[0]
            orig_ext = os.path.splitext(rel)[1]
            for ext in (orig_ext, ".dds", ".tga", ".png"):
                if not ext:
                    continue
                for cand in (
                    os.path.normpath(os.path.join(base_dir, rel)) if ext == orig_ext else "",
                    os.path.join(base_dir, "textures", fbase + ext),
                    os.path.join(base_dir, "..", "textures", fbase + ext),
                    os.path.join(base_dir, fbase + ext),
                ):
                    if cand and os.path.exists(cand):
                        tex_dict[tname] = cand
                        break
                if tname in tex_dict:
                    break

    end_meta = data.find(b"\x70\xfd\xff\xff\xff")
    if end_meta == -1:
        end_meta = len(data)
    meta = data[:end_meta]

    blocks_60 = [m.start() for m in re.finditer(b"\x60\xfd\xff\xff\xff", meta)]
    pat_param = re.compile(b"([A-Za-z0-9_]+)\x01\x00\x00\x00(.{4})", re.DOTALL)
    mesh_to_tex = {}

    color_priority = ("c_diffuseCol", "c_diffCol", "c_fins", "c_scaleCol")
    non_diffuse_samplers = {"c_bumpCol", "c_wetCol", "c_irid2DCol", "c_iridCube"}

    for i, b_start in enumerate(blocks_60):
        b_end = blocks_60[i + 1] if (i + 1) < len(blocks_60) else end_meta
        blk = meta[b_start:b_end]
        nlen = struct.unpack_from(uint_fmt, blk, 5)[0]
        bname = blk[9 : 9 + nlen].decode("ascii", errors="ignore").strip("\x00")

        if "_nvPrimaryRenderPass" not in bname:
            continue

        samplers = {}
        for pm in pat_param.finditer(blk):
            samp = pm.group(1).decode("ascii", errors="ignore")
            tlen = struct.unpack(uint_fmt, pm.group(2))[0]
            if 0 < tlen < 256:
                tval = blk[pm.end() : pm.end() + tlen].decode("ascii", errors="ignore")
                if tval in tex_dict and samp not in samplers:
                    samplers[samp] = tex_dict[tval]

        if not samplers:
            continue

        chosen_tex = None
        for key in color_priority:
            if key in samplers:
                chosen_tex = samplers[key]
                break

        if not chosen_tex:
            for samp, path in samplers.items():
                if samp in non_diffuse_samplers:
                    continue
                fbase_low = os.path.splitext(os.path.basename(path))[0].lower()
                if samp.lower().endswith(("col", "color")) or fbase_low.endswith(("col", "color")):
                    chosen_tex = path
                    break

        if not chosen_tex:
            chosen_tex = next(iter(samplers.values()))

        owner_mesh = re.sub(r"Shape_nvPrimaryRenderPass.*$", "", bname)
        if owner_mesh.endswith("ShapeShape"):
            owner_mesh = owner_mesh[:-5]

        sub_matches = re.findall(rf"{re.escape(owner_mesh)}_\d+".encode("ascii"), blk)
        target_mesh = sub_matches[-1].decode("ascii") if sub_matches else owner_mesh
        mesh_to_tex[target_mesh] = chosen_tex

    return mesh_to_tex


def apply_simple_diffuse_material(obj, mesh_name, mesh_to_tex, mat_cache):
    """Aplică un material simplu (Diffuse -> Principled BSDF) folosind harta pre-calculată."""
    diff_path = mesh_to_tex.get(mesh_name)
    if not diff_path:
        print(f"[MAT SKIP]      {mesh_name:24s} | Fara textura in nvPrimaryRenderPass")
        return

    if diff_path in mat_cache:
        obj.data.materials.clear()
        obj.data.materials.append(mat_cache[diff_path])
        return

    tex_label = os.path.splitext(os.path.basename(diff_path))[0]
    mat = bpy.data.materials.new(name=f"Mat_{tex_label}")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (400, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (100, 0)
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    img = bpy.data.images.load(diff_path, check_existing=True)
    tn = nt.nodes.new("ShaderNodeTexImage")
    tn.image = img
    tn.location = (-300, 0)
    nt.links.new(tn.outputs["Color"], bsdf.inputs["Base Color"])

    if diff_path.lower().endswith(".tga"):
        uv_n = nt.nodes.new("ShaderNodeTexCoord")
        uv_n.location = (-720, 0)
        map_n = nt.nodes.new("ShaderNodeMapping")
        map_n.inputs["Location"].default_value = (0.0, 1.0, 0.0)
        map_n.inputs["Scale"].default_value = (1.0, -1.0, 1.0)
        map_n.location = (-520, 0)
        nt.links.new(uv_n.outputs["UV"], map_n.inputs["Vector"])
        nt.links.new(map_n.outputs["Vector"], tn.inputs["Vector"])

    mat_cache[diff_path] = mat
    obj.data.materials.clear()
    obj.data.materials.append(mat)
