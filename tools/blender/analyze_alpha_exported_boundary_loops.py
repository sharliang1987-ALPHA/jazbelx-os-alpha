"""Analyze exported pelvis/thigh boundary loops without Blender or mesh edits."""
from __future__ import annotations
import json, math
from pathlib import Path

EXPECTED={"pelvis":32,"left_thigh":24,"right_thigh":24}
SAMPLES=96
EPS=1e-10

def distance(a,b):
    return math.sqrt(sum((x-y)**2 for x,y in zip(a,b)))

def resample_closed(points,count=SAMPLES):
    if len(points)<3 or count<3: raise ValueError("at least three points and samples required")
    lengths=[distance(points[i],points[(i+1)%len(points)]) for i in range(len(points))]
    perimeter=sum(lengths)
    if perimeter<=EPS: raise ValueError("zero-length boundary")
    cumulative=[0.0]
    for length in lengths: cumulative.append(cumulative[-1]+length)
    result=[]; edge=0
    for k in range(count):
        target=perimeter*k/count
        while edge<len(lengths)-1 and cumulative[edge+1]<target: edge+=1
        span=lengths[edge]
        t=0.0 if span<=EPS else (target-cumulative[edge])/span
        a,b=points[edge],points[(edge+1)%len(points)]
        result.append(tuple(a[j]+t*(b[j]-a[j]) for j in range(3)))
    return result

def register(reference,candidate):
    if len(reference)!=len(candidate) or len(reference)<3: raise ValueError("equal sample counts required")
    n=len(reference); best=None
    for direction in (1,-1):
        for shift in range(n):
            ds=[distance(reference[i],candidate[(shift+direction*i)%n]) for i in range(n)]
            rms=math.sqrt(sum(d*d for d in ds)/n)
            key=(rms,max(ds),shift,direction)
            if best is None or key<best[0]:
                best=(key,{"direction":direction,"phase_samples":shift,
                    "rms_distance_world":rms,"max_distance_world":max(ds),
                    "mean_distance_world":sum(ds)/n})
    return best[1]

def nearest_summary(a,b):
    ab=[min(distance(p,q) for q in b) for p in a]
    ba=[min(distance(q,p) for p in a) for q in b]
    return {"minimum_pair_distance_world":min(ab+ba),
            "mean_nearest_distance_world":(sum(ab)+sum(ba))/(len(ab)+len(ba)),
            "sampled_hausdorff_world":max(max(ab),max(ba))}

def load_export(path):
    payload=json.loads(Path(path).read_text(encoding="utf-8"))
    if payload.get("coordinate_space")!="world": raise ValueError("export must use world coordinates")
    loops=payload.get("loops")
    if not isinstance(loops,dict): raise ValueError("missing loops object")
    result={}
    for key,count in EXPECTED.items():
        entry=loops.get(key)
        if not isinstance(entry,dict): raise ValueError("missing loop: "+key)
        points=entry.get("points_world")
        if not isinstance(points,list) or len(points)!=count: raise ValueError(f"{key}: expected {count} points")
        if any(not isinstance(p,list) or len(p)!=3 or any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in p) for p in points):
            raise ValueError(f"{key}: invalid 3D coordinate")
        result[key]=[tuple(float(v) for v in p) for p in points]
    return result

def analyze(loops):
    sampled={k:resample_closed(v) for k,v in loops.items()}
    pairs={}
    for side in ("left_thigh","right_thigh"):
        pairs["pelvis_to_"+side]={
            "cyclic_registration":register(sampled["pelvis"],sampled[side]),
            "nearest_distance_summary":nearest_summary(sampled["pelvis"],sampled[side]),
        }
    return {"status":"EXPORTED_BOUNDARIES_ANALYZED",
        "coordinate_units":"source Blender world units; not assumed centimeters",
        "boundary_counts":{k:len(v) for k,v in loops.items()},
        "pairs":pairs,"mesh_modified":False,"transforms_applied":False,
        "vertices_reordered":False,"patch_created":False,
        "anatomy_verified":False,"registration_approved":False}

def main(input_path="alpha_pelvis_boundary_loops.json",output_path="alpha_pelvis_boundary_analysis.json"):
    report=analyze(load_export(input_path))
    Path(output_path).write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return report

if __name__=="__main__": main()
