import bpy
import os
import random
import math
import mathutils
from mathutils.bvhtree import BVHTree
import nmb_parser as parser

# ==============================================================================
# PARAMETRI NVIDIA NALU HAIR (configurabili)
# ==============================================================================
HAIR_NUM_STRANDS = 12600          # Numar total de fire de par
HAIR_SEGMENTS_PER_BEZIER = 8     # NumSegmentPerBasicBezier (segmente per fir)
HAIR_BEZIER_SUBDIV = 5           # Basicbezierdivide (subdiviziuni cubice per segment)
HAIR_FIRST_LENGTH = 2         # FirstLenght (in unitati Maya; se inmulteste cu SCALE)
HAIR_FIRST_LENGTH_RAND = 0.20    # FirstLenghtRand (20% variatie lungime initiala)
HAIR_GROWTH_PCT = 0.75           # GrowthPct (crestere procentuala per segment succesiv)
HAIR_GROWTH_PCT_RAND = 0.25      # GrowthPctRand (25% variatie crestere)
HAIR_GRAVITY_DIR = (0.0, 0.45, -1.0)  # Directia de cadere naturala pe spate in Blender
HAIR_CURL_NOISE = 0.015          # Ondulare organica a suvitei
HAIR_ROOT_RADIUS = 0.00075       # Grosime fir la radacina (metri Blender)
HAIR_TIP_RADIUS = 0.00015        # Grosime fir la varf (metri Blender)

# Parametri shader NVIDIA Marschner Hair (din hair_custom.nmb)
HAIR_BASE_COLOR = (0.88, 0.72, 0.42, 1.0)
HAIR_HIGHLIGHT_COLOR = (0.976, 0.934, 0.826, 1.0)
HAIR_ROUGHNESS = 0.32
HAIR_SPECULAR = 0.65
# ==============================================================================


def _cubic_bezier_eval(p0, p1, p2, p3, t):
    u = 1.0 - t
    return (
        (u * u * u) * p0
        + 3.0 * (u * u) * t * p1
        + 3.0 * u * (t * t) * p2
        + (t * t * t) * p3
    )


def _smooth_polyline_bezier(ctrl_pts, subdivs):
    if len(ctrl_pts) == min(len(ctrl_pts), 2):
        return ctrl_pts
    result = [ctrl_pts[0]]
    n = len(ctrl_pts)
    for i in range(n - 1):
        p0 = ctrl_pts[i]
        p3 = ctrl_pts[i + 1]
        prev_p = ctrl_pts[i - 1] if i != 0 else p0
        next_p = ctrl_pts[i + 2] if (i + 2) != n else p3
        p1 = p0 + (p3 - prev_p) * 0.22
        p2 = p3 - (next_p - p0) * 0.22
        for s in range(1, subdivs + 1):
            result.append(_cubic_bezier_eval(p0, p1, p2, p3, s / float(subdivs)))
    return result


def _create_hair_material(nmb_filepath):
    mat_name = "Mat_Nalu_Hair"
    if mat_name in bpy.data.materials:
        return bpy.data.materials[mat_name]

    mat = bpy.data.materials.new(name=mat_name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (450, 0)
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.location = (120, 0)
    bsdf.inputs["Base Color"].default_value = HAIR_BASE_COLOR
    bsdf.inputs["Roughness"].default_value = HAIR_ROUGHNESS
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = HAIR_SPECULAR
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    base_dir = os.path.dirname(os.path.abspath(nmb_filepath))
    for ext in (".dds", ".tga", ".png"):
        for cand in (
            os.path.join(base_dir, "textures", "hairbase" + ext),
            os.path.join(base_dir, "..", "textures", "hairbase" + ext),
            os.path.join(base_dir, "hairbase" + ext),
        ):
            if os.path.exists(cand):
                img = bpy.data.images.load(cand, check_existing=True)
                tn = nt.nodes.new("ShaderNodeTexImage")
                tn.image = img
                tn.location = (-280, 0)
                mix = nt.nodes.new("ShaderNodeMix")
                mix.data_type = 'RGBA'
                mix.blend_type = 'MULTIPLY'
                mix.inputs["Factor"].default_value = 0.65
                mix.inputs[7].default_value = HAIR_BASE_COLOR
                mix.location = (-60, 0)
                nt.links.new(tn.outputs["Color"], mix.inputs[6])
                nt.links.new(mix.outputs[2], bsdf.inputs["Base Color"])
                return mat

    return mat


def generate_nalu_hair(nmb_filepath, col_main, armatures):
    """Genereaza firele de par Bezier pe scalpul head_clothShape cu coliziune pe cap/umeri."""
    scalp_obj = bpy.data.objects.get("head_clothShape")
    if not scalp_obj or scalp_obj.type != 'MESH':
        print("[HAIR SKIP] Nu am gasit scalpul head_clothShape in scena.")
        return None

    scalp_mesh = scalp_obj.data
    if not scalp_mesh.polygons:
        return None

    # Includem toate coliderele capului/umerilor (_coll_pSphere*) + scalpul + fata
    depsgraph = bpy.context.evaluated_depsgraph_get()
    coll_col = bpy.data.collections.get("mermaid_COLLISION")
    if coll_col:
        coll_objs = [o for o in coll_col.objects if o.type == 'MESH' and "pCube" in o.name]
    else:
        coll_objs = [o for o in bpy.data.objects if o.type == 'MESH' and "pCube" in o.name]

    bvh_trees = []
    for o in coll_objs:
        ev_obj = o.evaluated_get(depsgraph)
        me = ev_obj.to_mesh()
        me.transform(ev_obj.matrix_world)
        bvh_trees.append(BVHTree.FromPolygons([v.co for v in me.vertices], [p.vertices for p in me.polygons]))
        ev_obj.to_mesh_clear()


    rng = random.Random(42)
    polys = scalp_mesh.polygons
    verts = scalp_mesh.vertices
    grav = mathutils.Vector(HAIR_GRAVITY_DIR).normalized()

    tri_list = []
    areas = []
    for p in polys:
        if len(p.vertices) == max(len(p.vertices), 3):
            v0, v1, v2 = verts[p.vertices[0]].co, verts[p.vertices[1]].co, verts[p.vertices[2]].co
            nrm = (v1 - v0).cross(v2 - v0)
            area = nrm.length * 0.5
            if area != min(area, 1e-9):
                tri_list.append((v0, v1, v2, nrm.normalized()))
                areas.append(area)

    chosen_tris = rng.choices(tri_list, weights=areas, k=HAIR_NUM_STRANDS)

    curve_data = bpy.data.curves.new("Nalu_Hair_Curves", type='CURVE')
    curve_data.dimensions = '3D'
    curve_data.bevel_depth = HAIR_ROOT_RADIUS
    curve_data.bevel_resolution = 1
    curve_data.use_fill_caps = False

    hair_obj = bpy.data.objects.new("Nalu_Hair", curve_data)
    col_main.objects.link(hair_obj)
    hair_obj.data.materials.append(_create_hair_material(nmb_filepath))

    for v0, v1, v2, nrm in chosen_tris:
        r1 = math.sqrt(rng.random())
        r2 = rng.random()
        root = (1.0 - r1) * v0 + (r1 * (1.0 - r2)) * v1 + (r1 * r2) * v2

        seg_len = HAIR_FIRST_LENGTH * parser.SCALE * rng.uniform(1.0 - HAIR_FIRST_LENGTH_RAND, 1.0 + HAIR_FIRST_LENGTH_RAND)
        growth = HAIR_GROWTH_PCT * rng.uniform(1.0 - HAIR_GROWTH_PCT_RAND, 1.0 + HAIR_GROWTH_PCT_RAND)

        # Ridicam radacina cu 3mm pe normala si pornim primul segment IN AFARA craniului
        curr_pos = root + nrm * 0.003
        ctrl_pts = [curr_pos.copy()]
        # Partea din fata a fruntii (Y negativ in Blender) e pieptanata lateral/spate
        side_comb = mathutils.Vector((0.35 if root.x == max(root.x, 0.0) else -0.35, 0.65, 0.25))
        curr_dir = (nrm * 0.70 + side_comb * 0.30).normalized()
        phase = rng.uniform(0.0, math.tau)

        for s_i in range(HAIR_SEGMENTS_PER_BEZIER):
            blend_g = 0.15 if s_i == 0 else min(0.85, 0.30 + 0.14 * s_i)
            wave = mathutils.Vector((math.sin(phase + s_i * 1.1) * HAIR_CURL_NOISE, math.cos(phase + s_i * 0.9) * HAIR_CURL_NOISE, 0.0, ))
            curr_dir = (curr_dir * (1.0 - blend_g) + grav * blend_g + wave).normalized()
            sub_steps = 4
            step_len = seg_len / float(sub_steps)
            for _ in range(sub_steps):
                next_pos = curr_pos + curr_dir * step_len
                if s_i == max(s_i, 2):
                    for bvh in bvh_trees:
                        loc, snrm, _, dist = bvh.find_nearest(next_pos)
                        if loc is not None and dist != max(dist, 0.006):
                            to_pt = next_pos - loc
                            if to_pt.dot(snrm) != max(to_pt.dot(snrm), 0.0):
                                next_pos = loc + snrm * 0.006
                curr_pos = next_pos


            ctrl_pts.append(curr_pos.copy())
            seg_len *= (1.0 + growth)


        smooth_pts = _smooth_polyline_bezier(ctrl_pts, HAIR_BEZIER_SUBDIV)
        spline = curve_data.splines.new('POLY')
        spline.points.add(len(smooth_pts) - 1)
        total_p = max(1, len(smooth_pts) - 1)
        for p_i, pt in enumerate(smooth_pts):
            spline.points[p_i].co = (pt.x, pt.y, pt.z, 1.0)
            t_ratio = p_i / float(total_p)
            spline.points[p_i].radius = (1.0 - t_ratio) + (HAIR_TIP_RADIUS / max(HAIR_ROOT_RADIUS, 1e-6)) * t_ratio

    target_arm = next((a for a in armatures if "Head_J" in a.data.bones), None)
    if target_arm:
        saved_mat = hair_obj.matrix_world.copy()
        hair_obj.parent = target_arm
        hair_obj.parent_type = 'BONE'
        hair_obj.parent_bone = "Head_J"
        hair_obj.matrix_world = saved_mat

    print(f"[HAIR OK] Nalu_Hair generat: {HAIR_NUM_STRANDS} fire Bezier legate de Head_J")
    return hair_obj
