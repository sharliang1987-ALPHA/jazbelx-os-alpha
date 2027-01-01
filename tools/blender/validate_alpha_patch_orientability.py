"""Combinatorial orientability check for polygon meshes represented by faces."""
from __future__ import annotations
from collections import defaultdict, deque

def analyze_orientability(faces):
    face_list=[tuple(face) for face in faces]
    incidence=defaultdict(list)
    errors=[]
    for fi,face in enumerate(face_list):
        if len(face)<3 or len(set(face))!=len(face):
            errors.append(f"invalid face at index {fi}")
            continue
        for i,a in enumerate(face):
            b=face[(i+1)%len(face)]
            key=tuple(sorted((a,b)))
            direction=1 if (a,b)==key else -1
            incidence[key].append((fi,direction))
    if errors:
        return {"valid_input":False,"errors":errors,"orientable":False,
                "face_count":len(face_list),"shared_edge_count":0}
    adjacency=defaultdict(list)
    for edge,uses in incidence.items():
        if len(uses)>2:
            errors.append(f"non-manifold edge {edge}")
        elif len(uses)==2:
            (a,da),(b,db)=uses
            # Neighbor face must be flipped iff both traverse the shared edge
            # in the same direction in the current input ordering.
            parity=1 if da==db else 0
            adjacency[a].append((b,parity))
            adjacency[b].append((a,parity))
    flips={}
    contradictions=[]
    for seed in range(len(face_list)):
        if seed in flips: continue
        flips[seed]=0
        queue=deque([seed])
        while queue:
            current=queue.popleft()
            for neighbor,parity in adjacency[current]:
                required=flips[current]^parity
                if neighbor not in flips:
                    flips[neighbor]=required
                    queue.append(neighbor)
                elif flips[neighbor]!=required:
                    contradictions.append((current,neighbor))
    orientable=not errors and not contradictions
    return {
        "valid_input":not errors,
        "errors":errors,
        "orientable":orientable,
        "face_count":len(face_list),
        "shared_edge_count":sum(1 for uses in incidence.values() if len(uses)==2),
        "boundary_edge_count":sum(1 for uses in incidence.values() if len(uses)==1),
        "orientation_flip_assignment":{str(k):v for k,v in flips.items()} if orientable else {},
        "contradiction_count":len(contradictions),
    }
