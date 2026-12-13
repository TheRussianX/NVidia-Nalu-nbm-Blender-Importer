import bpy
import os
import sys
import importlib
import mathutils


# Caută calea reală a text-block-ului curent din Blender
script_filepath = bpy.context.space_data.text.filepath if getattr(bpy.context, "space_data", None) and getattr(bpy.context.space_data, "text", None) else __file__

# Fallback dacă scriptul este rulat altfel (ex: din consolă sau alt editor)
if not script_filepath or script_filepath == __file__:
    for text in bpy.data.texts:
        if text.filepath.endswith("main_importer.py"):
            script_filepath = text.filepath
            break

MODULE_DIR = os.path.dirname(os.path.abspath(bpy.path.abspath(script_filepath)))

if MODULE_DIR not in sys.path:
    sys.path.insert(0, MODULE_DIR)

import nmb_parser
import nmb_bones_and_skinning
import nmb_geometry
import nmb_materials
import nmb_blendshapes
import nmb_hair
import nmb_animations

# Reincarcam modulele la fiecare rulare din Blender Text Editor
for mod in (nmb_parser, nmb_bones_and_skinning, nmb_geometry, nmb_materials, nmb_blendshapes, nmb_hair, nmb_animations):
    importlib.reload(mod)

NMB_FILE_PATH = r"d:\DVD-Games\Nalu\mermaid.nmb"
IMPORT_BLENDSHAPES = True
IMPORT_HAIR = True
IMPORT_ANIMATION = True
ANIM_NMB_PATH = r"d:\DVD-Games\Nalu\models\mermaid_anim_dance.nmb"


def import_nmb_complete(filepath):
    with open(filepath, "rb") as f:
        data = f.read()

    base_name = os.path.splitext(os.path.basename(filepath))[0]
    col = bpy.data.collections.new(f"{base_name}_COMPLETE")
    bpy.context.collection.children.link(col)
    col_coll = bpy.data.collections.new(f"{base_name}_COLLISION")
    col.children.link(col_coll)

    # 1. Schelet & ierarhia nodurilor 0x80
    armatures, nodes_80 = nmb_bones_and_skinning.build_scene_and_armatures(data, base_name, col)

    # 2. Harta texturilor diffuse
    mesh_to_tex = nmb_materials.build_mesh_to_diffuse_map(data, filepath)
    mat_cache = {}

    # 3. Numele expresiilor faciale (daca e activat)
    expr_names = nmb_blendshapes.extract_expression_names(data) if IMPORT_BLENDSHAPES else []
    morphed_objects = []

    # 4. Geometrie, materiale, skinning si blend shapes
    for mesh_name, sub_chunk in nmb_parser.iter_geometry_chunks(data):
        streams = nmb_geometry.extract_mesh_streams(sub_chunk)
        if not streams[0]:
            continue

        skin_tuple = nmb_bones_and_skinning.extract_mesh_skin_data(data, mesh_name, sub_chunk)
        is_skinned = bool(skin_tuple[0]) and len(skin_tuple[2]) == len(streams[0])

        rigid_node = None
        fallback_bone = None
        if not is_skinned:
            rname, mv_bone = nmb_bones_and_skinning.get_rigid_transform_node(data, mesh_name, nodes_80)
            if rname and rname in nodes_80:
                rigid_node = nodes_80[rname]
            if mv_bone:
                fallback_bone = mv_bone

        node_mat = rigid_node["world_mat"] if rigid_node else mathutils.Matrix.Identity(4)
        obj, is_collider = nmb_geometry.create_blender_mesh_object(mesh_name, streams, node_mat, col, col_coll)

        if not is_collider:
            nmb_materials.apply_simple_diffuse_material(obj, mesh_name, mesh_to_tex, mat_cache)

        nmb_bones_and_skinning.apply_skinning_or_bone_parent(obj, armatures, skin_tuple, rigid_node, fallback_bone)

        if IMPORT_BLENDSHAPES and not is_collider:
            if nmb_blendshapes.apply_blendshapes_to_mesh(obj, sub_chunk, expr_names):
                morphed_objects.append(obj)

    # 5. Sincronizare prin Drivers intre fata si gene/sprancene/saci lacrimali
    if IMPORT_BLENDSHAPES and morphed_objects:
        face_obj = bpy.data.objects.get("face_MSHShape")
        if face_obj:
            slaves = [o for o in morphed_objects if o != face_obj]
            nmb_blendshapes.setup_shape_key_drivers(face_obj, slaves)

    # 6. Par procedural (curbe Bezier pe scalpul head_clothShape)
    if IMPORT_HAIR:
        nmb_hair.generate_nalu_hair(filepath, col, armatures)

    # 7. Animatii (schelet + expresii faciale)
    if IMPORT_ANIMATION:
        nmb_animations.import_nmb_animation(ANIM_NMB_PATH, armatures, filepath)



if __name__ == "__main__":
    import_nmb_complete(NMB_FILE_PATH)
