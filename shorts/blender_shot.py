"""Render one cinematic 3D shot of a real-world object with Blender (runs inside Blender).

  blender -b -P shorts/blender_shot.py -- spec.json

spec.json: {"model": "x.glb", "hdri": "x.hdr" or null, "set": "studio|living room|desk|dark|outdoor",
            "move": "push_in|pull_out|orbit|dolly|rise|top_down", "spin": false, "seconds": 6,
            "fps": 30, "width": 1080, "height": 1920, "out": "shot.mp4",
            "engine": "EEVEE" (default) or "CYCLES", "samples": 32}

The model is scaled to ~1 unit and stood on a floor that matches the set, lit by the HDRI plus a
key and a rim light, filmed by a 50mm camera with shallow depth of field that moves smoothly
(eased) over the shot. Called by shorts.media.fetch_3d; also importable as the bpy module for tests.
"""
import json
import math
import sys

import bpy
from mathutils import Vector

# floor colour, roughness, key light colour, rim light colour, world strength
SETS = {
    "studio": ((0.06, 0.06, 0.07), 0.35, (1.0, 0.97, 0.92), (0.55, 0.7, 1.0), 0.8),
    "living room": ((0.23, 0.16, 0.11), 0.95, (1.0, 0.78, 0.55), (0.5, 0.6, 1.0), 0.6),
    "desk": ((0.32, 0.2, 0.11), 0.45, (1.0, 0.9, 0.78), (0.6, 0.75, 1.0), 0.7),
    "dark": ((0.015, 0.015, 0.02), 0.22, (0.75, 0.85, 1.0), (1.0, 0.25, 0.55), 0.25),
    "outdoor": ((0.18, 0.2, 0.15), 0.9, (1.0, 0.95, 0.85), (0.7, 0.8, 1.0), 1.0),
}


def spec():
    argv = sys.argv
    return json.load(open(argv[argv.index("--") + 1] if "--" in argv else argv[-1]))


def material(name, color, rough, emit=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Roughness"].default_value = rough
    return m


def import_model(path):
    before = set(bpy.data.objects)
    if path.lower().endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    elif path.lower().endswith(".obj"):
        bpy.ops.wm.obj_import(filepath=path)
    elif path.lower().endswith(".fbx"):
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        raise SystemExit(f"unsupported model {path}")
    new = [o for o in bpy.data.objects if o not in before]
    meshes = [o for o in new if o.type == "MESH"]
    if not meshes:
        raise SystemExit("model has no meshes")
    for o in new:  # drop cameras/lights that came with the model
        if o.type in ("CAMERA", "LIGHT"):
            bpy.data.objects.remove(o)
    root = bpy.data.objects.new("subject", None)
    bpy.context.scene.collection.objects.link(root)
    for o in bpy.context.scene.objects:
        if o.parent is None and o is not root and o.type not in ("CAMERA", "LIGHT"):
            o.parent = root
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    size = max(mx - mn) or 1.0
    s = 1.0 / size
    root.scale = (s, s, s)
    root.location = (-(mn.x + mx.x) / 2 * s, -(mn.y + mx.y) / 2 * s, -mn.z * s)
    return root, (mx.z - mn.z) * s


def setup_world(hdri, strength):
    w = bpy.data.worlds.new("world")
    bpy.context.scene.world = w
    w.use_nodes = True
    nt = w.node_tree
    bg = nt.nodes["Background"]
    bg.inputs["Strength"].default_value = strength
    if hdri:
        env = nt.nodes.new("ShaderNodeTexEnvironment")
        env.image = bpy.data.images.load(hdri)
        nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    else:
        bg.inputs["Color"].default_value = (0.02, 0.02, 0.025, 1)


def area_light(name, loc, color, power, size, target):
    d = bpy.data.lights.new(name, "AREA")
    d.color, d.energy, d.size = color, power, size
    o = bpy.data.objects.new(name, d)
    bpy.context.scene.collection.objects.link(o)
    o.location = loc
    c = o.constraints.new("TRACK_TO")
    c.target = target
    return o


def camera_path(move, height, n):
    """(start, end) camera positions; the camera always looks at the subject's middle."""
    mid = height / 2
    e = max(0.35, mid + 0.2)  # eye height
    if move == "pull_out":
        return Vector((0.4, -2.3, e)), Vector((0.6, -3.5, e + 0.25))
    if move == "orbit":
        a0, a1, r = math.radians(-40), math.radians(40), 3.0
        return [Vector((r * math.sin(a), -r * math.cos(a), e + 0.15)) for a in (a0, a1)]
    if move == "dolly":
        return Vector((-0.9, -3.0, e)), Vector((0.9, -3.0, e))
    if move == "rise":
        return Vector((0.2, -2.8, 0.12)), Vector((0.3, -2.6, height + 1.0))
    if move == "top_down":
        return Vector((0.05, -0.4, 3.4)), Vector((-0.05, -0.2, 2.6))
    return Vector((0.5, -3.6, e + 0.2)), Vector((0.3, -2.4, e))  # push_in (default)


def main():
    S = spec()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    floor_col, rough, key_col, rim_col, world_k = SETS.get(S.get("set", "studio"), SETS["studio"])

    root, height = import_model(S["model"])
    target = bpy.data.objects.new("look", None)
    scene.collection.objects.link(target)
    target.location = (0, 0, height / 2)

    bpy.ops.mesh.primitive_plane_add(size=60, location=(0, 0, 0))
    bpy.context.object.data.materials.append(material("floor", floor_col, rough))

    setup_world(S.get("hdri"), world_k)
    area_light("key", (-2.2, -1.6, 2.6), key_col, 350, 2.0, target)
    area_light("rim", (2.0, 2.2, 1.8), rim_col, 260, 1.2, target)

    cam_data = bpy.data.cameras.new("cam")
    cam_data.lens = 50
    cam_data.dof.use_dof = True
    cam_data.dof.focus_object = target
    cam_data.dof.aperture_fstop = 2.2
    cam = bpy.data.objects.new("cam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    tr = cam.constraints.new("TRACK_TO")
    tr.target = target

    fps, secs = int(S.get("fps", 30)), float(S.get("seconds", 6))
    n = max(2, int(fps * secs))
    scene.render.fps = fps
    scene.frame_start, scene.frame_end = 1, n
    a, b = camera_path(S.get("move", "push_in"), height, n)
    for f, p in ((1, a), (n, b)):
        cam.location = p
        cam.keyframe_insert("location", frame=f)
    if S.get("spin"):
        for f, ang in ((1, 0.0), (n, 2 * math.pi * secs / 8)):
            root.rotation_euler = (0, 0, ang)
            root.keyframe_insert("rotation_euler", frame=f)
        for fc in (root.animation_data.action.fcurves if root.animation_data else []):
            for k in fc.keyframe_points:
                k.interpolation = "LINEAR"  # constant turntable speed

    r = scene.render
    r.resolution_x, r.resolution_y = int(S.get("width", 1080)), int(S.get("height", 1920))
    r.resolution_percentage = 100
    engine = S.get("engine", "EEVEE")
    if engine == "CYCLES":
        r.engine = "CYCLES"
        scene.cycles.samples = int(S.get("samples", 32))
        scene.cycles.use_denoising = True
    else:
        for name in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
            try:
                r.engine = name
                break
            except TypeError:
                continue
        scene.eevee.taa_render_samples = int(S.get("samples", 32))
    r.use_motion_blur = True
    for vt in ("AgX", "Filmic"):
        try:
            scene.view_settings.view_transform = vt
            break
        except TypeError:
            continue
    r.image_settings.file_format = "FFMPEG"
    r.ffmpeg.format = "MPEG4"
    r.ffmpeg.codec = "H264"
    r.ffmpeg.constant_rate_factor = "HIGH"
    r.filepath = S["out"]
    bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main()
