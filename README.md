Modular importer for nmb files contained inside NVidia's demo Nalu, made by Google Gemini. Tested with Blender v.4.5.4 LTS. This importer can import meshes, bones, animations, and assign diffuse textures to meshes. It cannot translate yet the CG shaders FP30 or FP40 used by Nalu. If you import mermaid.all.nmb you won't get the facial animations. Feel free to upgrade the script yourself.  

Complete Binary Specification of the NVIDIA .nmb Format (v2.0) by couresy of Google Gemini  
The .nmb (NVIDIA Maya Binary / Scene Graph) format exists in two structural variants, identifiable by the first 16 bytes of the file header:  
    1. Scene / Geometry / Shader Files (mermaid.nmb, hair_custom.nmb, background.nmb): organized as a stack-based hierarchical binary tree.  
    2. Animation Files (mermaid_anim.nmb, mermaid_anim_dance.nmb): marked with 00 00 00 A0 at offset 0x0C, organized as a linear sequence of animation tracks and interpolation curves.  

PART I: Scene Files (Stack-Based Binary Tree)  
1. General Node Structure (Chunk Framing)  
All blocks follow the same 9-byte header, followed by the node name and payload:  
Relative Offset	Size	Value / Type	Meaning  
0x00	1 byte	TAG (0x10..0xC0)	Chunk type identifier  
0x01	4 bytes	FD FF FF FF (0xFFFFFFFD)	Universal block-open marker  
0x05	4 bytes	uint32 (nlen)	Length of the node name in bytes  
0x09	nlen bytes	ASCII	Node / resource / mesh name  
0x09 + nlen	variable	bytes (and nested child nodes)	Data payload  
End of block	4 bytes	FC FF FF FF (0xFFFFFFFC)	Universal block-close marker (pop from stack)  

2. Complete Map of Chunk Types (TAG)  
Tag (Hex)	Scene Role	Payload Contents (0x09 + nlen)  
0x10	Extra Geometry Streams	Stores overflow vertex attributes for large meshes (e.g., a2v.objNormal, c_texCoord, boneWeights0..1, boneIndices0..1 for Fins_MSHShape, stored inside recycled face_MSHShape_blend_0_X containers).  
0x20	Texture Resource	Relative path to the texture file on disk (.dds, .tga, .png, e.g., ..\textures\Arm_lo_top_col.dds) or internal render target identifiers (subsurfacePass_depthTarget, OSM1..4).  
0x2A	Camera	Projection parameters (FOV, near/far clipping planes) for scene cameras (cameraShape1, TrackingCAM1Shape, sugar_camShape).  
0x30	Light	Light source parameters (spotLightShape1, pointLightShape1 — color, intensity, cone angle).  
0x40	Cg Shader Resource	References to vertex/fragment shader files (.fp30, .fp40, .vp30, .cg) and program names (_f for fragment, _v for vertex).  
0x41	Shader Parameter Block	Uniform constants passed to the shader (morphWeight0..48, PrimaryHighlight, Transmittance, eta, density).  
0x50	Render State	GPU rasterization and blending states (RasterShadowHair, BlendHair, TextureStateRepeat, DepthNoDepth).  
0x60	Render Pass Instance / Material	Binds geometry to materials within a render pass (_nvPrimaryRenderPass, _shadowPass, _subsurfacePass, _proxyPass).  
0x70	Raw Geometry (Mesh)	Contains vertex attribute streams, skinning data, blend shapes, and polygon index buffers.  
0x80	Transform / Joint Node	Maya scene hierarchy (groups, rigid transforms, collision hulls pCube* / _coll_pSphere*, facial expression groups mermaid_face_*, and skeleton joints).  
0x90	Sub-Mesh / Deformer Reference	Link sub-block inside render instances (e.g., face_MSHShape_blend_0_37_<1> inside Fins_MSHShapeShape_nvPrimaryRenderPass).  
0xC0	Render Pass Definition	Configuration of a full render pass (nvPrimaryRenderPass, shadowPass, subsurfacePass, proxyPass, shadow_pass1..4).  

3. Internal Layout of Complex Chunks  
A. Chunk 0x80 — Transforms, Joints, Facial Expressions, and Colliders  
Depending on the payload length immediately following the node name, data is stored in two formats (little-endian, angles in radians):  
    • Joint / Bone Format (len == 99 bytes):  
        ? 0x04 (3x float32): Scale (sx, sy, sz)  
        ? 0x14 (3x float32): Rotate (rx, ry, rz)  
        ? 0x24 (3x float32): Rotate Axis (ra_x, ra_y, ra_z)  
        ? 0x34 (3x float32): Joint Orient (jo_x, jo_y, jo_z)  
        ? 0x44 (3x float32): Translate (tx, ty, tz)  
        ? 0x5C (uint32): Rotate Order (0=XYZ, 1=YZX, 2=ZXY, 3=XZY, 4=YXZ, 5=ZYX)  
    • Full Maya Transform Format (len >= 136 bytes):  
        ? 0x04..0x74: Rotate Pivot, Rotate Pivot Translate, Scale, Scale Pivot, Scale Pivot Translate, Rotate, Rotate Axis, Translate.  
        ? 0x84 (uint32): inheritsTransform (0 or 1, present if len > 136).  
        ? 0x8C (uint32): Rotate Order (present if len >= 144).  
    • Special Nodes in the 0x80 Hierarchy:  
        ? Facial Expression Groups (49 total): Root nodes (SmileClosed2 ... SadStart2), each containing 9 child nodes: 8 eyelash/tear-duct meshes (lashUpRlong*, tearLowRt*) + mermaid_face_<ExpressionName>.  
        ? Collision Hulls (pCube14..39 and _coll_pSphere1..11): 0x80 nodes parented directly under skeleton joints (Head_J, Neck1_J, Chest_J, Tail01..11_J), linked to geometry inside proxyPass_group.  
B. Chunk 0x60 & 0x70 — Two Skinning Methods (Bone Palettes)  
    1. Standard Skinning (inside 0x60 nvPrimaryRenderPass — e.g., body, hands, face):  
        ? The bone palette is stored as an indexed list: 08 00 00 00 + "model[i]" + 01 00 00 00 + uint32(len) + joint_name.  
    2. Local-Palette Skinning (inside the 0x70 header — e.g., Fins_MSHShape):  
        ? The palette of up to 12 bones is stored directly at the start of the 0x70 chunk: "bone0" + 01 00 00 00 + uint32(len) + joint_name (Tail11_J, Tail03_J ... Pelvis_J).  
        ? Uses up to 8 bone influences per vertex split across two stream pairs: boneWeights0 + boneIndices0 (first 4 bones) and boneWeights1 + boneIndices1 (next 4 bones).  
C. Chunk 0x70 — Geometry Streams and Blend Shapes  
Each mesh contains one or more vertex sub-blocks delimited by Cg a2v.* attributes:  
Stream Identifier	Data Header	Data Format	Description  
a2v.objCoord\x01	FF FF FF FF + uint32 + uint32 count	count × 3 float32	Vertex positions (x, y, z) in Maya space  
a2v.objNormal\x01	FF FF FF FF + uint32 + uint32 count	count × 3 float32	Per-vertex normals (nx, ny, nz)  
a2v.c_texCoord\x01	FF FF FF FF + uint32 + uint32 count	count × 2 float32	UV coordinates (u, 1.0 - v) (plus c_texCoord1, c_texCoord2)  
a2v.boneWeights0..1\x01	FF FF FF FF + uint32 + uint32 count	count × N float32	Skinning weights (N = 1..4 per set; up to 8 total)  
a2v.boneIndices0..1\x01	FF FF FF FF + uint32 + uint32 count	count × N float32	Indices into the mesh's bone palette  
a2v.objCoordDiff0..48\x01	FF FF FF FF + uint32 + uint32 count	count × 3 float32	Morph Targets / Blend Shapes (dx, dy, dz deltas relative to objCoord)  
a2v.objNormalDiff0..48\x01	FF FF FF FF + uint32 + uint32 count	count × 3 float32	Normal deltas for each of the 49 facial expressions  
70 00 00 00 03 00 00 00	uint32 + uint32 num_idx	num_idx × uint16	Triangle List (independent triangles)  
70 00 00 00 05 00 00 00	uint32 + uint32 num_idx	num_idx × uint16	Triangle Strip (0xFFFF as primitive restart)  
(Note: Blend shapes are present simultaneously on face_MSHShape and on the 8 eyelash/eyebrow/tear-duct meshes polySurfaceShape24..31.)  

PART II: Animation Files (0x00 0x00 0x00 0xA0)  
1. File Header (First 36 Bytes)  
    • 0x00: 01 00 00 00 (magic)  
    • 0x04: 0B 00 00 00 (version = 11)  
    • 0x0C: 00 00 00 A0 (animation clip identifier)  
    • Each file stores a single continuous timeline at 30 FPS (mermaid_anim_dance.nmb = 9.20s / 276 frames; mermaid_anim.nmb = 64.67s / 1940 frames).  
2. Animation Track Structure (12 03 00 A0)  
    • 0x00: 12 03 00 A0 (track start marker)  
    • 0x04: 00 00 00 00 + uint32(nlen) + NodeName (e.g., Tail01_J, Head_J, R_EYE_GRP)  
    • 0x0C + nlen: 01 00 00 00 + uint32(plen) + PropName (rotation, translation, scale)  
    • Followed by 02 00 00 00 and 3 sub-curves 15 01 00 A0 (for X, Y, Z axes).  
    • For facial expressions, channels are stored after the last skeleton joint (L_Wrist_J) as:  
*_blend_0_<INDEX>* + 01 00 00 00 + ... + value + 02 00 00 00 + 1 sub-curve 15 01 00 A0.  
3. Sub-Curve Structure (15 01 00 A0)  
    • Fixed 60-byte header:  
        ? 0x00 (4B): 15 01 00 A0  
        ? 0x04 (12B): tag 0 + float64 (startTime in seconds)  
        ? 0x10 (12B): tag 1 + float64 (endTime in seconds)  
        ? 0x1C (8B): tag 2 + uint32 (preInfinity)  
        ? 0x24 (8B): tag 3 + uint32 (postInfinity)  
        ? 0x2C (8B): tag 4 + uint32 (isWeighted)  
        ? 0x34 (8B): tag 5 + uint32 (numKeys — exact keyframe count)  
    • Compact keyframe array (numKeys × 32 bytes, starting at 0x3C):  
        ? 0x00 (float32): time (in seconds; frame = time * 30.0)  
        ? 0x04 (float32): value (in radians for rotation, in Maya cm units for translation, 0.0..1.0 for morphWeight)  
        ? 0x08 (2x uint32): inTangentType, outTangentType (e.g., 9 = Maya Auto/Spline)  
        ? 0x10 (4x float32): inAngle/Weight, outAngle/Weight  

PART III: Procedural Hair and Vertex Shader Deformations  
    1. Hair (hair_custom.nmb + .cfg): Contains no static geometry in .nmb; hair_custom.nmb only defines shadow passes (OSM1..4) and the Marschner hair shader. Strands are generated procedurally from the head_clothShape scalp (NumSegmentPerBasicBezier=6..8, Basicbezierdivide=5, GrowthPct=0.50..0.75) and collide against pCube* hulls.  
    2. Sea Creature (SeaCreatureShape) and Underwater Plants (plants_slid.nmb): Combine skeletal skinning (SC_J1..SC_J4) with a procedural sinusoidal twist in the Vertex Shader (twist = noise.x + sin(y / 300.0)).

