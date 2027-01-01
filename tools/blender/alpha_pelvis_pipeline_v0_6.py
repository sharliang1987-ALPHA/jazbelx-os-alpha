#!/usr/bin/env blender --background --python
"""ALPHA pelvis one-pass QuadriFlow retopology + topology validation.
Run:
 blender --background --python alpha_pelvis_pipeline_v0_6.py -- --input INPUT.obj --output-dir OUT --target-faces 12000
Input units are provisional. This does not calibrate against photos or certify rig readiness.
"""
import argparse, bpy, bmesh, json, math, os, sys, traceback
from collections import Counter, defaultdict

def arguments():
    av=sys.argv
    av=av[av.index("--")+1:] if "--" in av else []
    p=argparse.ArgumentParser()
    p.add_argument("--input",required=True); p.add_argument("--output-dir",required=True)
    p.add_argument("--target-faces",type=int,default=12000); p.add_argument("--seed",type=int,default=7)
    p.add_argument("--no-symmetry",action="store_true"); p.add_argument("--preserve-boundary",action="store_true")
    return p.parse_args(av)

def import_mesh(path):
    if not os.path.isfile(path): raise FileNotFoundError(path)
    before=set(bpy.data.objects)
    if hasattr(bpy.ops.wm,"obj_import"): bpy.ops.wm.obj_import(filepath=path)
    else: bpy.ops.import_scene.obj(filepath=path)
    found=[o for o in set(bpy.data.objects)-before if o.type=="MESH"]
    if len(found)!=1: raise RuntimeError("Expected one mesh; imported %d"%len(found))
    o=found[0]; bpy.context.view_layer.objects.active=o; o.select_set(True)
    bpy.ops.object.transform_apply(location=False,rotation=True,scale=True)
    return o

def stats(obj):
    bm=bmesh.new(); bm.from_mesh(obj.data); bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    incidence=Counter(len(e.link_faces) for e in bm.edges)
    sizes=Counter(len(f.verts) for f in bm.faces)
    areas=[float(f.calc_area()) for f in bm.faces]
    boundary=sum(len(e.link_faces)==1 for e in bm.edges)
    nonmanifold=sum(not e.is_manifold for e in bm.edges)
    loose=sum(len(e.link_faces)==0 for e in bm.edges)
    unseen=set(v.index for v in bm.verts); components=0
    while unseen:
        components+=1; start=unseen.pop(); stack=[start]
        while stack:
            v=bm.verts[stack.pop()]
            for e in v.link_edges:
                w=e.other_vert(v).index
                if w in unseen: unseen.remove(w); stack.append(w)
    out={"vertices":len(bm.verts),"edges":len(bm.edges),"faces":len(bm.faces),
         "face_size_distribution":dict((str(k),v) for k,v in sorted(sizes.items())),
         "all_quads":bool(bm.faces and set(sizes)=={4}),"boundary_edges":boundary,
         "nonmanifold_edges":nonmanifold,"loose_edges":loose,
         "edge_incidence_distribution":dict((str(k),v) for k,v in sorted(incidence.items())),
         "degenerate_faces":sum(not math.isfinite(a) or a<=1e-12 for a in areas),
         "components":components,"euler_characteristic":len(bm.verts)-len(bm.edges)+len(bm.faces),
         "vertex_valence_distribution":dict((str(k),v) for k,v in sorted(Counter(len(v.link_edges) for v in bm.verts).items())),
         "area_min":min(areas) if areas else None,"area_mean":sum(areas)/len(areas) if areas else None,
         "dimensions":[float(x) for x in obj.dimensions]}
    bm.free(); return out

def main():
    a=arguments()
    if a.target_faces<1000: raise ValueError("target-faces must be >= 1000")
    outdir=os.path.abspath(a.output_dir); os.makedirs(outdir,exist_ok=True)
    bpy.ops.object.select_all(action="SELECT"); bpy.ops.object.delete(use_global=False)
    src=import_mesh(os.path.abspath(a.input)); source_stats=stats(src)
    if not hasattr(bpy.ops.object,"quadriflow_remesh"): raise RuntimeError("QuadriFlow operator unavailable")
    result=bpy.ops.object.quadriflow_remesh(target_faces=a.target_faces,
        use_mesh_symmetry=not a.no_symmetry,use_preserve_sharp=False,
        use_preserve_boundary=a.preserve_boundary,smooth_normals=True,mode="FACES",seed=a.seed)
    if "FINISHED" not in result: raise RuntimeError("QuadriFlow result: "+str(result))
    obj=bpy.context.view_layer.objects.active
    if not obj or obj.type!="MESH": raise RuntimeError("No remeshed mesh")
    obj.name="ALPHA_Pelvis_RetopologyCandidate_v0_6"
    bpy.ops.object.mode_set(mode="EDIT"); bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.normals_make_consistent(inside=False); bpy.ops.object.mode_set(mode="OBJECT")
    s=stats(obj)
    checks={"nonempty":s["vertices"]>0 and s["faces"]>0,"all_quads":s["all_quads"],
            "closed":s["boundary_edges"]==0,"manifold":s["nonmanifold_edges"]==0,
            "no_loose_edges":s["loose_edges"]==0,"single_component":s["components"]==1,
            "no_degenerate_faces":s["degenerate_faces"]==0}
    obj_path=os.path.join(outdir,"ALPHA_Pelvis_Retopologized_v0_6.obj")
    blend_path=os.path.join(outdir,"ALPHA_Pelvis_Retopologized_v0_6.blend")
    report_path=os.path.join(outdir,"ALPHA_Pelvis_Retopology_Report_v0_6.json")
    bpy.ops.object.select_all(action="DESELECT"); obj.select_set(True); bpy.context.view_layer.objects.active=obj
    if hasattr(bpy.ops.wm,"obj_export"): bpy.ops.wm.obj_export(filepath=obj_path,export_selected_objects=True)
    else: bpy.ops.export_scene.obj(filepath=obj_path,use_selection=True)
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    report={"version":"0.6.0","blender":bpy.app.version_string,"input":os.path.abspath(a.input),
      "source_mesh":source_stats,"retopology_mesh":s,"target_faces":a.target_faces,"seed":a.seed,
      "symmetry_enabled":not a.no_symmetry,"hard_checks":checks,"hard_checks_passed":all(checks.values()),
      "status":"complete" if all(checks.values()) else "complete_with_validation_failures",
      "outputs":{"obj":obj_path,"blend":blend_path,"report":report_path},
      "limitations":["Provisional scene units, not centimeters.","No photo calibration performed.",
       "Quad topology checks do not prove good deformation; rig-weight and pose tests remain necessary."]}
    with open(report_path,"w",encoding="utf-8") as f: json.dump(report,f,indent=2,ensure_ascii=False)
    print("ALPHA_PELVIS_REPORT="+json.dumps(report,ensure_ascii=False))

if __name__=="__main__":
    try: main()
    except Exception as e: print("ALPHA_PELVIS_PIPELINE_FAILED",repr(e)); traceback.print_exc(); raise
