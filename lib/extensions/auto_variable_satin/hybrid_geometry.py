"""Conservative decomposition of compound paths, preserving winding and holes.
No external dependencies. Overlapping bounding boxes are resolved only when
boundaries can be proved disjoint; uncertain groups remain on the old engine.
"""
import numpy as np
from .geometry_first import direct_column, clean


def _cross(a,b): return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def contains(p,q):
    a=p; b=np.roll(p,-1,axis=0); y=q[1]; x=q[0]
    use=(a[:,1]>y)!=(b[:,1]>y); a,b=a[use],b[use]
    return bool(np.count_nonzero(a[:,0]+(y-a[:,1])*(b[:,0]-a[:,0])/(b[:,1]-a[:,1])>x)%2)


def related(p,q,margin=.04):
    # Near-touching edges are deliberately kept together. Compare only edge
    # pairs with overlapping expanded bounding boxes, in bounded batches.
    if np.any(p.max(0)+margin<q.min(0)) or np.any(q.max(0)+margin<p.min(0)): return False
    if contains(p,q[0]) or contains(q,p[0]): return True
    a=p; b=np.roll(p,-1,axis=0); c=q; d=np.roll(q,-1,axis=0)
    lo2=np.minimum(c,d); hi2=np.maximum(c,d)
    for i in range(0,len(a),64):
        x,y=a[i:i+64],b[i:i+64]; lo=np.minimum(x,y); hi=np.maximum(x,y)
        ii,jj=np.where(np.all(lo[:,None,:]<=hi2[None,:,:]+margin,axis=2)&np.all(hi[:,None,:]+margin>=lo2[None,:,:],axis=2))
        # Bounding-box proximity alone is enough to conservatively retain a group.
        if len(ii): return True
    return False


def components(rings,margin=.04):
    p=[clean(r) for r in rings]; n=len(p); parent=list(range(n))
    def root(i):
        while parent[i]!=i: i=parent[i]
        return i
    for i in range(n):
        for j in range(i):
            if root(i)!=root(j) and related(p[i],p[j],margin): parent[root(i)]=root(j)
    groups={}
    for i in range(n): groups.setdefault(root(i),[]).append(i)
    return list(groups.values())


def hybrid_partition(rings,minimum,maximum,nonzero,margin=.04,partial_remainders=None):
    """Extract closed filled components from compound paths, including islands
    inside holes. The original order and winding of fallback rings is retained.
    Only extract a region with an independently verified zero exterior winding,
    disjoint boundaries and no other contour in its filled band.
    """
    from .boundary_pairing import winding,boundary_contact,signed_area
    p=[clean(r) for r in rings]; n=len(p)
    if not n: return [],[]
    if any(len(q)<3 for q in p): return [],list(range(n))
    area=np.array([abs(signed_area(q)) for q in p]); lo=np.array([q.min(0) for q in p]); hi=np.array([q.max(0) for q in p])
    parents=[]
    for i in range(n):
        ids=np.flatnonzero((area>area[i]+1e-9)&np.all(lo<=lo[i],axis=1)&np.all(hi>=hi[i],axis=1))
        ids=[int(j) for j in ids if winding(p[j],p[i][0])!=0]
        parents.append(min(ids,key=lambda j:area[j]) if ids else -1)
    children={i:[] for i in range(n)}
    for i,j in enumerate(parents):
        if j>=0: children[j].append(i)
    direct=[]; used=set()
    # Larger components first, but a nested island inside an already extracted
    # hole can also be extracted: the parent+hole cancel outside their band.
    for i in sorted(range(n),key=lambda j:-area[j]):
        if i in used or len(children[i])>(8 if partial_remainders is not None else 2): continue
        ids=[i]+children[i]
        if any(j in used for j in ids): continue
        # Exterior winding at a boundary point, excluding this component.
        # Other contours cannot change the winding inside the band without
        # intersecting a boundary or being wholly contained in the band.
        others=[j for j in range(n) if j not in ids]
        w=sum(winding(p[j],p[i][0]) for j in others if np.all(lo[j]<=p[i][0]) and np.all(hi[j]>=p[i][0]))
        if (w!=0 if nonzero else w%2!=0): continue
        safe=True
        for j in others:
            if np.any(hi[j]+margin<lo[i]) or np.any(lo[j]-margin>hi[i]): continue
            if any(boundary_contact(p[k],p[j],margin) for k in ids): safe=False; break
            if winding(p[i],p[j][0]) and not any(winding(p[k],p[j][0]) for k in ids[1:]):
                safe=False; break
        if not safe: continue
        rest=None
        if len(ids)>3:
            from .multi_partition import peel_multi_hole
            zz,rest=peel_multi_hole([p[j] for j in ids],minimum,maximum,nonzero)
            if zz and rest:
                from .branch_partition import branches
                strips,rest=branches(rest,minimum,maximum)
                zz.extend(strips)
        elif len(ids)==3:
            from .junction_partition import split_two_holes
            zz=split_two_holes([p[j] for j in ids],minimum,maximum,nonzero)
        else:
            z=direct_column([p[j] for j in ids],minimum,maximum,nonzero)
            zz=None if z is None else [z]
        if zz:
            direct.extend((ids,z) for z in zz); used.update(ids)
            if rest is not None: partial_remainders.append((ids,rest))
    return direct,[i for i in range(n) if i not in used]


def route_hybrid(cols,direct):
    # Reorder intact columns without reversing direct rails or changing seams.
    # Keep vector guides attached to their own columns.
    pool=[(l,r,None) for l,r in cols]+[(z[0],z[1],z[2]) for _,z in direct]
    if not pool: return []
    out=[pool.pop(0)]
    while pool:
        l,r,_=out[-1]; end=(l[-1]+r[-1])/2
        _,i=min((float(np.linalg.norm(end-(a[0]+b[0])/2)),i) for i,(a,b,g) in enumerate(pool))
        out.append(pool.pop(i))
    return out
