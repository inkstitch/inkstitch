"""Conservative vector fast path. No rasterization or new dependencies.
Works on flattened SVG boundaries in physical mm; polygon vertices are retained.
"""
import numpy as np


def area(p):
    return .5*float(np.sum(p[:,0]*np.roll(p[:,1],-1)-p[:,1]*np.roll(p[:,0],-1)))


def clean(p):
    p=np.asarray(p,float)
    if len(p)>1 and np.linalg.norm(p[0]-p[-1])<1e-9: p=p[:-1]
    if len(p): p=p[np.linalg.norm(p-np.roll(p,1,axis=0),axis=1)>1e-9]
    return p


def convex(p):
    if len(p)<3 or not np.isfinite(p).all() or abs(area(p))<1e-9: return False
    d=np.roll(p,-1,axis=0)-p
    c=d[:,0]*np.roll(d[:,1],-1)-d[:,1]*np.roll(d[:,0],-1)
    # Convexity plus every vertex on the interior side of every edge.
    if np.min(c)<-1e-8 and np.max(c)>1e-8: return False
    sign=np.sign(area(p))
    for a,v in zip(p,d):
        q=p-a; h=v[0]*q[:,1]-v[1]*q[:,0]
        if np.min(h*sign)< -1e-8: return False
    return True


def arc(p):
    d=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]
    return d/d[-1]


def at(p,t,u): return np.column_stack([np.interp(u,t,p[:,i]) for i in range(2)])


def ring_pair(rings,nonzero):
    a,b=map(clean,rings)
    if not convex(a) or not convex(b): return None
    if nonzero and area(a)*area(b)>0: return None
    if abs(area(a))<abs(area(b)): a,b=b,a
    if area(a)*area(b)<0: b=b[::-1]
    ca=(a.min(0)+a.max(0))/2; cb=(b.min(0)+b.max(0))/2
    ea=np.ptp(a,axis=0); eb=np.ptp(b,axis=0)
    if min(ea)<=0 or min(eb)<=0 or np.linalg.norm(ca-cb)>.002: return None
    k=float(np.mean(eb/ea))
    if not 0<k<1: return None
    # Convex quadrilateral rings with corresponding parallel sides (including
    # rectangular frames of constant thickness) need not be homothetic.
    if len(a)==len(b)==4:
        sign=np.sign(area(a))
        for x,y in zip(a,np.roll(a,-1,axis=0)):
            v=y-x; q=b-x
            if np.min(sign*(v[0]*q[:,1]-v[1]*q[:,0]))<=1e-8: return None
        av=np.roll(a,-1,axis=0)-a; av/=np.linalg.norm(av,axis=1)[:,None]
        for j in range(4):
            c=np.roll(b,-j,axis=0); bv=np.roll(c,-1,axis=0)-c; bv/=np.linalg.norm(bv,axis=1)[:,None]
            if np.min(np.sum(av*bv,axis=1))<.999999: continue
            # Seam halfway along longest side. Eight control positions bracket
            # corners, avoiding the seam itself and preserving every vertex.
            i=int(np.argmax(np.linalg.norm(np.roll(a,-1,axis=0)-a,axis=1)))
            a=np.roll(a,-i,axis=0); c=np.roll(c,-i,axis=0)
            def samples(x):
                out=[]
                for h in range(4):
                    u,v=x[h],x[(h+1)%4]
                    for t in (0.,.20,.50,.80): out.append(u+t*(v-u))
                out=np.array(out); out=np.roll(out,-2,axis=0)
                return np.vstack([out,out[0]])
            return samples(a),samples(c),True
        return None
    if np.max(abs(eb-ea*k))>.003: return None
    # Align ring start; accept only a verified homothetic pairing. Different
    # point counts are fine when the starting positions correspond.
    j=int(np.argmin(np.linalg.norm(b-(cb+k*(a[0]-ca)),axis=1)))
    b=np.roll(b,-j,axis=0)
    a=np.vstack([a,a[0]]); b=np.vstack([b,b[0]])
    ta,tb=arc(a),arc(b)
    u=np.unique(np.r_[ta,tb,np.linspace(0,1,33)])
    # Remove almost coincident parameter samples, but preserve genuine corners.
    u=u[np.r_[True,np.diff(u)>1e-10]]; u[-1]=1.
    l,r=at(a,ta,u),at(b,tb,u)
    if np.max(np.linalg.norm(r-(cb+k*(l-ca)),axis=1))>.004: return None
    # Start on a side, not at a corner. Rotate both rails at a matched midpoint.
    i=int(np.argmax(np.linalg.norm(np.diff(l,axis=0),axis=1)))
    def cut(p):
        m=(p[i]+p[i+1])/2
        return np.vstack([m,p[i+1:-1],p[:i+1],m])
    return cut(l),cut(r),True


def strip_pair(p):
    p=clean(p)
    if len(p)!=4 or not convex(p): return None
    options=[]
    for i in range(2):
        q=np.roll(p,-i,axis=0); l=q[:2]; r=q[2:][::-1]
        lengths=np.linalg.norm(np.diff(np.array([l,r]),axis=1),axis=2).ravel()
        widths=np.linalg.norm(l-r,axis=1)
        if min(lengths)<max(widths)*1.5: continue
        if np.dot(l[1]-l[0],r[1]-r[0])<.8*np.prod(lengths): continue
        options.append((min(lengths)/max(widths),l,r))
    if not options: return None
    _,l,r=max(options,key=lambda x:x[0]); t=np.linspace(0,1,5)[:,None]
    return l[0]+t*(l[1]-l[0]),r[0]+t*(r[1]-r[0]),False


def _classic_column(rings,minimum,maximum,nonzero=False):
    from .satin_core import valid_column,_rung_ok
    if len(rings)==2:
        result=ring_pair(rings,nonzero)
        if result is None: result=radial_ring_pair(rings,nonzero)
    elif len(rings)==1: result=strip_pair(rings[0])
    else: return None
    if result is None: return None
    l,r,closed=result
    w=np.linalg.norm(l-r,axis=1)
    if min(w)<minimum-1e-8 or max(w)>maximum+1e-8 or not valid_column(l,r): return None
    # Area identity on the original vector polygons, not on raster pixels.
    target=abs(area(clean(rings[0]))) if not closed else abs(abs(area(clean(rings[0])))-abs(area(clean(rings[1]))))
    actual=abs(area(np.concatenate([l,r[::-1]])))
    if abs(actual-target)>max(1e-8,target*1e-8): return None
    # For homologous rails, matched arclength already determines direction.
    # Use three validated rungs, spread along the rails; no corner fan of guides.
    t=arc(l); guides=[]
    if closed and len(l)==17:
        # For a polygon ring keep two guides on each straight side, bracketing
        # the corners. The cut is in the middle of the first side.
        for i in (1,3,5,7,9,11,13,15):
            a,b=l[i],r[i]
            if not _rung_ok(a,b,l,r,guides): return None
            guides.append((a,b))
        return l,r,guides,closed,target,actual
    for u in (.25,.50,.75):
        order=np.argsort(abs(t-u))
        for i in order:
            if i==0 or i==len(l)-1: continue
            a,b=l[i],r[i]
            if _rung_ok(a,b,l,r,guides): guides.append((a,b)); break
    if len(guides)!=3: return None
    return l,r,guides,closed,target,actual


def radial_ring_pair(rings,nonzero):
    """Pair two nested convex polygons by rays through a common interior point.
    Include every boundary vertex angle: the rails retain all original edges.
    Restricted to curved/multivertex rings; quadrilateral behavior stays stable.
    """
    a,b=map(clean,rings)
    if max(len(a),len(b))<=4 or not convex(a) or not convex(b): return None
    if nonzero and area(a)*area(b)>0: return None
    if abs(area(a))<abs(area(b)): a,b=b,a
    if area(a)<0: a=a[::-1]
    if area(b)<0: b=b[::-1]
    # Strict containment: each inner vertex lies on the inside of every outer edge.
    for x,y in zip(a,np.roll(a,-1,axis=0)):
        v=y-x; q=b-x
        if np.min(v[0]*q[:,1]-v[1]*q[:,0])<=1e-9: return None
    center=b.mean(0)
    angles=[]
    for p in (a,b):
        q=p-center; t=np.mod(np.arctan2(q[:,1],q[:,0]),2*np.pi); angles.extend(t.tolist())
    u=np.sort(np.r_[angles,np.linspace(0,2*np.pi,33)[:-1]])
    u=u[np.r_[True,np.diff(u)>1e-10]]
    # Find unique positive intersection of a ray with a convex boundary.
    def rail(p):
        q=p-center; v=np.roll(q,-1,axis=0)-q
        out=[]
        for theta in u:
            d=np.array([np.cos(theta),np.sin(theta)])
            den=d[0]*v[:,1]-d[1]*v[:,0]; good=abs(den)>1e-12
            t=np.divide(q[:,0]*v[:,1]-q[:,1]*v[:,0],den,out=np.zeros_like(den),where=good)
            z=np.divide(q[:,0]*d[1]-q[:,1]*d[0],den,out=np.zeros_like(den),where=good)
            hits=t[good&(z>=-1e-8)&(z<=1+1e-8)&(t>0)]
            if not len(hits) or np.ptp(hits)>1e-6: return None
            out.append(center+hits.mean()*d)
        return np.array(out)
    l,r=rail(a),rail(b)
    if l is None or r is None: return None
    # Cut at the midpoint of a corresponding segment, away from vertices.
    i=int(np.argmax(np.linalg.norm(np.roll(l,-1,axis=0)-l,axis=1)))
    def cut(p):
        m=(p[i]+p[(i+1)%len(p)])/2
        return np.vstack([m,p[i+1:],p[:i+1],m])
    return cut(l),cut(r),True


def direct_column(rings,minimum,maximum,nonzero=False):
    result=_classic_column(rings,minimum,maximum,nonzero)
    if result is not None: return result
    from .boundary_pairing import general_column
    result=general_column(rings,minimum,maximum,nonzero)
    if result is None: return None
    from .angle_pairing import improve
    return improve(result,minimum,maximum)
