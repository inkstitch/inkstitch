"""Local vector separators for a band with multiple holes.

Unlike a global half-plane cut, a chord only partitions the connected interior
interval that it crosses. Other lobes on the same scanline are left intact.
Only a complete, validated single-hole satin band is peeled from the region.
The remaining vector boundaries (including any unsupported holes) are retained.
NumPy only; no rasterization in this module.
"""
import numpy as np
from .geometry_first import clean, direct_column
from .boundary_pairing import signed_area, simple, winding, boundary_contact, cross


def split_chord(p, i, j, a, b):
    """Split a simple polygon on an interior chord between two edge interiors."""
    if i == j: return None
    if i > j: i,j,a,b=j,i,b,a
    first=clean(np.vstack([a,p[i+1:j+1],b]))
    second=clean(np.vstack([b,p[j+1:],p[:i+1],a]))
    if min(len(first),len(second))<3: return None
    return first,second


def candidates(p,holes,index,minimum,limit=20):
    """Find short, local chords near a chosen hole; rank before validation."""
    h=holes[index]; other=[q for i,q in enumerate(holes) if i!=index]
    center=(h.min(0)+h.max(0))/2; q=np.roll(p,-1,axis=0)
    # Align sampling with nearby hole centers in addition to the angular grid.
    deltas=np.array([(z.min(0)+z.max(0))/2-center for z in other]);
    dirs=np.r_[np.arange(48)*np.pi/48,np.arctan2(deltas[:,1],deltas[:,0])]
    dirs=np.unique(np.round(np.mod(dirs,np.pi),6))
    distances=np.unique(np.maximum(minimum+1e-5,[.22,.28,.34,.42,.55,.72,1.0]))
    found=[]
    for theta in dirs:
        axis=np.array([np.cos(theta),np.sin(theta)]); tangent=np.array([-axis[1],axis[0]])
        proj=p@axis; hp=h@axis; hc=center@tangent
        for cut in np.r_[hp.min()-distances,hp.max()+distances]:
            v=proj-cut; vn=np.roll(v,-1)
            if np.min(abs(v))<1e-9:continue
            ids=np.flatnonzero((v>0)!=(vn>0))
            if len(ids)<2 or len(ids)%2:continue
            ends=p[ids]+(q[ids]-p[ids])*(v[ids]/(v[ids]-vn[ids]))[:,None]
            ts=ends@tangent; order=np.argsort(ts)
            # On a simple polygon, intervals between alternating crossings are inside.
            for k in range(0,len(order),2):
                x,y=order[k:k+2]; a,b=ends[x],ends[y]; length=float(ts[y]-ts[x])
                if length<minimum or length>12:continue
                lateral=max(ts[x]-hc,hc-ts[y],0.)
                if lateral>max(1.,minimum):continue
                # Reject line segments crossing any hole, including near touches.
                chord=np.array([a,b]); mn=chord.min(0)-minimum*.9; mx=chord.max(0)+minimum*.9
                if any(np.all(z.max(0)>=mn) and np.all(z.min(0)<=mx) and boundary_contact(chord,z,minimum*.9) for z in holes):continue
                pair=split_chord(p,int(ids[x]),int(ids[y]),a,b)
                if pair is None:continue
                u,w=pair
                if not winding(u,h[0]):u,w=w,u
                if not winding(u,h[0]) or any(winding(u,z[0]) for z in other):continue
                if not all(winding(w,z[0]) for z in other):continue
                # Prefer short cuts with a narrow band around the hole, but
                # preserve enough thickness for both sides of the separator.
                cost=length+.4*min(abs(cut-hp.min()),abs(cut-hp.max()))+2*lateral
                found.append((cost,u,w,chord))
    chosen=[]
    for item in sorted(found,key=lambda z:z[0]):
        if all(min(np.linalg.norm(item[3]-x[3]),np.linalg.norm(item[3]-x[3][::-1]))>.11 for x in chosen):
            chosen.append(item)
            if len(chosen)>=limit:break
    return chosen


def normalize_seam(p):
    # SVG exports occasionally repeat a nearly identical start/end point,
    # forming a microscopic self-intersection. Only drop that endpoint if
    # the result is simple and the area change is negligible.
    p=clean(p)
    if simple(p):return p
    if len(p)>3 and np.linalg.norm(p[0]-p[-1])<1e-5:
        q=p[:-1]
        if abs(signed_area(q)-signed_area(p))<1e-7 and simple(q):return q
    return None


def peel_multi_hole(rings,minimum,maximum,nonzero,limit=5):
    """Return vector columns plus an exact polygonal remainder, or no change.

    This is deliberately partial: a complex crown or unsupported junction is
    not silently filled by a bad satin. Input is an independent filled region.
    Original hole contours are never moved. The outer contour and the peeled
    hole must be simple. A sub-micrometre-scale closure defect may be
    normalized only after an area and simplicity check.
    """
    if not 4<=len(rings)<=9:return [],list(rings)
    if sum(map(len,rings))>6500:return [],list(rings)
    normalized=[normalize_seam(x) for x in rings]
    if any(x is None for x in normalized):return [],list(rings)
    p,*holes=normalized
    if any(len(q)<3 or not winding(p,q[0]) for q in holes):return [],list(rings)
    if nonzero and any(signed_area(p)*signed_area(q)>=0 for q in holes):return [],list(rings)
    if any(boundary_contact(p,q) for q in holes):return [],list(rings)
    if any(boundary_contact(a,b) or winding(a,b[0]) or winding(b,a[0]) for i,a in enumerate(holes) for b in holes[:i]):return [],list(rings)
    initial=abs(signed_area(p))-sum(abs(signed_area(q)) for q in holes)
    if initial<=0:return [],list(rings)
    out=[]
    # Try smaller holes first (large lobes remain in the residual), one
    # validated partition at a time. Retry after each successful split.
    for _ in range(limit):
        if len(holes)<2:break
        accepted=False
        for i in sorted(range(len(holes)),key=lambda i:abs(signed_area(holes[i]))):
            h=holes[i]
            if not simple(h):continue
            for _,u,w,chord in candidates(p,holes,i,minimum,limit=8):
                if not simple(u) or not simple(w):continue
                if abs(abs(signed_area(u))+abs(signed_area(w))-abs(signed_area(p)))>1e-7:continue
                z=direct_column([u,h],minimum,maximum,nonzero)
                if z is None:z=paired_node_ring(u,h,minimum,maximum)
                if z is None:continue
                from .angle_pairing import quality,guide_pair
                from .boundary_pairing import _cells_ok
                pair=guide_pair(z[0],z[1],z[2]) if z[2] else (z[0],z[1]);
                if pair is None or not _cells_ok(*pair,minimum,maximum):continue
                if quality(z)[0]>24.:continue
                if abs(z[4]-(abs(signed_area(u))-abs(signed_area(h))))>1e-7:continue
                out.append(z); p=w; holes.pop(i); accepted=True; break
            if accepted:break
        if not accepted:break
    if not out:return [],list(rings)
    if len(holes)==1:
        z=direct_column([p,holes[0]],minimum,maximum,nonzero)
        if z is not None:
            out.append(z); p=None; holes=[]
    rest=[p]+holes if p is not None else []
    remaining=abs(signed_area(p))-sum(abs(signed_area(q)) for q in holes) if p is not None else 0.
    if abs(sum(z[4] for z in out)+remaining-initial)>max(1e-7,1e-8*initial):return [],list(rings)
    return out,rest


def paired_node_ring(outer,inner,minimum,maximum):
    """Last vector option for a band when no safe explicit guide set exists.

    Both rails have identical node counts and validated monotone pairing.
    No arbitrary guide placement or rail extrapolation. Limit the search to
    small single-hole bands, and use only if all cells and angle score pass.
    """
    from .junction_partition import _zipper,_regularize
    from .boundary_pairing import _cut,_cells_ok
    from .angle_pairing import score
    a,b=outer,inner
    if signed_area(a)<0:a=a[::-1]
    if signed_area(b)<0:b=b[::-1]
    if len(a)+len(b)>600:return None
    target=abs(signed_area(a))-abs(signed_area(b))
    va=np.roll(a,-1,axis=0)-a;vb=np.roll(b,-1,axis=0)-b
    ids=np.unique(np.r_[np.linspace(0,len(a)-1,4,dtype=int),np.argmax(np.linalg.norm(va,axis=1))])
    for i in ids[:3]:
        q=a[i]+.5*va[i]; t=np.clip(np.sum((q-b)*vb,axis=1)/np.maximum(np.sum(vb*vb,axis=1),1e-24),0,1)
        d=np.linalg.norm(q-b-t[:,None]*vb,axis=1);j=int(np.argmin(d))
        if not minimum<=d[j]<=maximum:continue
        l,r=_cut(a,int(i),.5),_cut(b,j,float(t[j]))
        uv=_zipper(l,r,minimum,maximum)
        if uv is None:continue
        pair=_regularize(l,r,uv,minimum,maximum)
        if pair is None:continue
        l,r=pair
        actual=abs(signed_area(np.vstack([l,r[::-1]])))
        if abs(actual-target)>max(1e-7,target*1e-8):continue
        if not _cells_ok(l,r,minimum,maximum) or score(l,r)[0]>24.:continue
        return l,r,[],True,target,actual
    return None
