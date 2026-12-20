"""Conservative vector boundary pairing for polygonal SVG outlines (mm).

No rasterization and no extra runtime dependencies.  A candidate is accepted
only if its ordered rail cells form a positive, complete partition of the input
polygon.  This is a geometric test, not a simulator of Ink/Stitch needle paths.
"""
import numpy as np

EPS=1e-9

def cross(a,b): return a[...,0]*b[...,1]-a[...,1]*b[...,0]

def signed_area(p): return .5*float(np.sum(cross(p,np.roll(p,-1,axis=0))))

def arclen(p):
    return np.r_[0.,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]

def interp(p,s,t):
    return np.column_stack([np.interp(t,s,p[:,j]) for j in range(2)])

def winding(p,point):
    a=p-point; b=np.roll(a,-1,axis=0); c=cross(a,b)
    return int(np.count_nonzero((a[:,1]<=0)&(b[:,1]>0)&(c>0))-np.count_nonzero((a[:,1]>0)&(b[:,1]<=0)&(c<0)))

def _segment_distance2(a,b,c,d):
    def pd(p,x,y):
        v=y-x; t=np.clip(np.sum((p-x)*v,axis=1)/np.maximum(np.sum(v*v,axis=1),1e-24),0,1)
        z=p-x-t[:,None]*v; return np.sum(z*z,axis=1)
    return np.minimum.reduce([pd(a,c,d),pd(b,c,d),pd(c,a,b),pd(d,a,b)])

def boundary_contact(p,q,margin=0.,same=False):
    """Detect intersection/touch/proximity of polygon edges, not containment."""
    if np.any(p.max(0)+margin<q.min(0)) or np.any(q.max(0)+margin<p.min(0)): return False
    a=p; b=np.roll(p,-1,axis=0); c=q; d=np.roll(q,-1,axis=0)
    lo2=np.minimum(c,d); hi2=np.maximum(c,d); tol=max(margin,1e-8)
    for i in range(0,len(a),64):
        x,y=a[i:i+64],b[i:i+64]; lo=np.minimum(x,y); hi=np.maximum(x,y)
        ii,jj=np.where(np.all(lo[:,None,:]<=hi2[None,:,:]+tol,axis=2)&np.all(hi[:,None,:]+tol>=lo2[None,:,:],axis=2))
        ii+=i
        if same:
            ok=(jj>ii+1)&~((ii==0)&(jj==len(p)-1)); ii,jj=ii[ok],jj[ok]
        if not len(ii): continue
        aa,bb,cc,dd=a[ii],b[ii],c[jj],d[jj]
        u=bb-aa; v=dd-cc
        c1=cross(u,cc-aa); c2=cross(u,dd-aa); c3=cross(v,aa-cc); c4=cross(v,bb-cc)
        if np.any(((c1>0)&(c2<0)|(c1<0)&(c2>0))&((c3>0)&(c4<0)|(c3<0)&(c4>0))): return True
        if np.any(_segment_distance2(aa,bb,cc,dd)<=tol*tol): return True
    return False

def simple(p):
    if len(p)<3 or not np.isfinite(p).all() or abs(signed_area(p))<=1e-9: return False
    d=np.roll(p,-1,axis=0)-p; nxt=np.roll(d,-1,axis=0)
    # Adjacent edges normally share only a vertex; a collinear reversal is
    # an overlapping boundary and must not be hidden by that exemption.
    if np.any((abs(cross(d,nxt))<=1e-12)&(np.sum(d*nxt,axis=1)<0)): return False
    return not boundary_contact(p,p,same=True)


def collinear_vertices(p):
    """Remove only redundant vertices lying on the same straight segment."""
    while len(p)>3:
        a=np.roll(p,1,axis=0); b=np.roll(p,-1,axis=0); v=b-a; w=p-a
        t=np.sum(w*v,axis=1)/np.maximum(np.sum(v*v,axis=1),1e-24)
        redundant=(abs(cross(v,w))<=1e-10*np.linalg.norm(v,axis=1))&(t>0)&(t<1)
        if not np.any(redundant) or np.count_nonzero(~redundant)<3: break
        p=p[~redundant]
    return p

def _cells_ok(l,r,minimum,maximum):
    if len(l)<2 or len(l)!=len(r) or not np.isfinite(l).all() or not np.isfinite(r).all(): return False
    w=r-l; widths=np.linalg.norm(w,axis=1)
    if widths.min()<minimum-1e-7 or widths.max()>maximum+1e-7: return False
    # Width can reach a minimum between adjacent sections, not only at nodes.
    dw=np.diff(w,axis=0); t=np.clip(-np.sum(w[:-1]*dw,axis=1)/np.maximum(np.sum(dw*dw,axis=1),1e-24),0,1)
    if np.min(np.linalg.norm(w[:-1]+t[:,None]*dw,axis=1))<minimum-1e-7: return False
    # Every quadrilateral must have the same orientation. Their oriented
    # boundaries telescope to the two rails plus the original end caps.
    cells=np.stack([l[:-1],r[:-1],r[1:],l[1:]],axis=1)
    edges=np.roll(cells,-1,axis=1)-cells
    corners=cross(edges,np.roll(edges,-1,axis=1))
    areas=.5*np.sum(cross(cells-cells[:,:1],np.roll(cells-cells[:,:1],-1,axis=1)),axis=1)
    orient=np.sign(areas.sum())
    if orient==0 or np.any(areas*orient<=1e-12) or np.any(corners*orient < -1e-9): return False
    # Do not accept a single cell reversing stitch direction by a large angle.
    return bool(np.all(np.sum(w[:-1]*w[1:],axis=1)>=.35*widths[:-1]*widths[1:]-1e-10))

def _sample_pair(l,r,anchors=None):
    sl,sr=arclen(l),arclen(r)
    if min(sl[-1],sr[-1])<1e-8: return None
    if anchors is None: u,v=np.array([0.,sl[-1]]),np.array([0.,sr[-1]])
    else: u,v=anchors
    if np.any(np.diff(u)<=1e-9) or np.any(np.diff(v)<=1e-9): return None
    # Include every original vertex on both rails, as well as a bounded set
    # of control positions. The exported polylines retain the exact edges.
    t=np.sort(np.r_[sl,np.interp(sr,v,u),u,np.linspace(0,sl[-1],max(5,min(512,int(np.ceil(sl[-1]/.18))+1)))])
    t=t[np.r_[True,np.diff(t)>1e-9]]; t[0]=0.; t[-1]=sl[-1]
    return interp(l,sl,t),interp(r,sr,np.interp(t,u,v))

def _corners(p,threshold=28):
    d=np.diff(p,axis=0); n=np.linalg.norm(d,axis=1)
    a=np.arctan2(cross(d[:-1],d[1:]),np.sum(d[:-1]*d[1:],axis=1))
    ids=np.flatnonzero((abs(a)>np.deg2rad(threshold))&(n[:-1]>EPS)&(n[1:]>EPS))+1
    return ids,np.sign(a[ids-1])

def _nearest_positions(points,rail,s):
    a=rail[:-1]; v=np.diff(rail,axis=0); vv=np.sum(v*v,axis=1)
    out=[]
    for q in points:
        t=np.clip(np.sum((q-a)*v,axis=1)/np.maximum(vv,1e-24),0,1)
        j=int(np.argmin(np.sum((q-a-t[:,None]*v)**2,axis=1)))
        out.append(s[j]+t[j]*(s[j+1]-s[j]))
    return np.array(out)

def _anchor_candidates(l,r):
    sl,sr=arclen(l),arclen(r)
    # Match corresponding sharp turns first, rather than equal distances
    # from the seam. This keeps mitered bends and tread chevrons intact.
    for th in (35,20,50):
        i,a=_corners(l,th); j,b=_corners(r,th)
        if len(i) and len(i)==len(j) and np.array_equal(a,b):
            yield np.r_[0.,sl[i],sl[-1]],np.r_[0.,sr[j],sr[-1]]
    yield None
    # A monotone map derived from nearest points helps unequal curved rails.
    # Discard nonmonotone/ambiguous projections rather than forcing them.
    for count in (12,24,48):
        u=np.linspace(0,sl[-1],count+2); v=_nearest_positions(interp(l,sl,u),r,sr); v[0]=0.;v[-1]=sr[-1]
        if np.all(np.diff(v)>1e-7): yield u,v
        v=np.linspace(0,sr[-1],count+2); u=_nearest_positions(interp(r,sr,v),l,sl);u[0]=0.;u[-1]=sl[-1]
        if np.all(np.diff(u)>1e-7): yield u,v

def _guides(l,r,minimum,maximum):
    """Select strategic rungs; validate the interpolated rail-cell proxy.

    At least three extended, nonintersecting rungs; add only when the
    arclength mapping would otherwise differ materially from the paired cells.
    """
    from .satin_core import _rung_ok
    sl,sr=arclen(l),arclen(r); n=len(l)
    if n<5: return None
    selected=[0,n-1]; guides=[]; used=set()
    # Choose interior samples with valid extended intersections, separated
    # from the seam and each other on both rails.
    def add_near(idx,left=0,right=None):
        if right is None: right=n-1
        order=np.argsort(abs(sl-sl[idx]))
        for k in order:
            k=int(k)
            if k<=left or k>=right or k in used: continue
            if abs(sl[k]-sl[idx])>max(.25,.5*np.linalg.norm(r[idx]-l[idx])): break
            if min(sl[k]-sl[left],sl[right]-sl[k],sr[k]-sr[left],sr[right]-sr[k])<1e-7: continue
            if _rung_ok(l[k],r[k],l,r,guides):
                guides.append((l[k],r[k]));selected.append(k);used.add(k); return True
        return False
    for frac in (.25,.5,.75):
        if not add_near(int(np.argmin(abs(sl-frac*sl[-1])))): return None
    # Refine correspondence, not vertex positions. Limit number of guides:
    # a difficult candidate should go to the fallback rather than explode.
    for _ in range(29):
        sel=sorted(selected); worst=0.; target=None
        for i,j in zip(sel,sel[1:]):
            if j-i<=1: continue
            u=sl[i:j+1]; v=sr[i]+(u-sl[i])/(sl[j]-sl[i])*(sr[j]-sr[i]); pred=interp(r,sr,v)
            w=r[i:j+1]-l[i:j+1]; z=pred-l[i:j+1]
            width=np.linalg.norm(w,axis=1)
            err=np.maximum(np.linalg.norm(pred-r[i:j+1],axis=1)/np.minimum(.12,np.maximum(.025,.12*width)),
                           np.arccos(np.clip(np.sum(w*z,axis=1)/np.maximum(1e-15,width*np.linalg.norm(z,axis=1)),-1,1))/np.deg2rad(18))
            err[0]=err[-1]=0
            # A bad interpolated cell is not fixed by just reporting area.
            # Refine at the largest correspondence error, or the midpoint.
            trial=_sample_pair(l[i:j+1],r[i:j+1])
            invalid=trial is None or not _cells_ok(*trial,minimum,maximum)
            k=int(np.argmax(err)); score=float(err[k]);
            if invalid:
                score=max(2.,score)
                if k==0 or k==j-i: k=(j-i)//2
            if score>worst and score>1.: worst=score;target=(i+k,i,j)
        if target is None:
            # Validate the combined piecewise arclength correspondence, not
            # merely the independent spans. Ink/Stitch's real stitch plan is
            # still a separate test.
            sel=sorted(selected); trial=_sample_pair(l,r,(sl[sel],sr[sel]))
            if trial is None or not _cells_ok(*trial,minimum,maximum): return None
            return [(l[k],r[k]) for k in sorted(used)]
        if not add_near(*target): return None
    return None

def _try_pair(l,r,closed,target,minimum,maximum):
    # Reject almost square blobs masquerading as a long open satin strip.
    if not closed and min(arclen(l)[-1],arclen(r)[-1])<1.25*max(np.linalg.norm(l[0]-r[0]),np.linalg.norm(l[-1]-r[-1])): return None
    for anchors in _anchor_candidates(l,r):
        z=_sample_pair(l,r,anchors)
        if z is None: continue
        a,b=z
        if not _cells_ok(a,b,minimum,maximum): continue
        actual=abs(signed_area(np.vstack([a,b[::-1]])))
        if abs(actual-target)>max(1e-7,target*1e-8): continue
        g=_guides(a,b,minimum,maximum)
        if g is not None: return a,b,g,closed,target,actual
    return None

def _clip_kernel(p,center_poly):
    """Kernel of a CCW polygon: intersection of all interior halfplanes."""
    k=center_poly
    for a,b in zip(p,np.roll(p,-1,axis=0)):
        v=b-a; values=cross(v,k-a); out=[]
        for x,y,fx,fy in zip(k,np.roll(k,-1,axis=0),values,np.roll(values,-1)):
            if fx>=1e-10: out.append(x)
            if (fx>=1e-10)!=(fy>=1e-10): out.append(x+(y-x)*(fx-1e-10)/(fx-fy))
        if len(out)<3: return None
        k=np.asarray(out)
    return k

def _radial(a,b,minimum,maximum,target):
    # The common star kernel allows nonconvex rings as well as convex ones.
    lo=b.min(0); hi=b.max(0); box=np.array([lo,[hi[0],lo[1]],hi,[lo[0],hi[1]]])
    centers=[b.mean(0),(lo+hi)/2]
    def inside(p,c): return np.min(cross(np.roll(p,-1,axis=0)-p,c-p))>1e-10
    center=next((c for c in centers if inside(a,c) and inside(b,c)),None)
    if center is None:
        k=_clip_kernel(b,box)
        if k is None: return None
        k=_clip_kernel(a,k)
        if k is None: return None
        center=k.mean(0)
        if not inside(a,center) or not inside(b,center): return None
    # Angularly ordered edges have a unique ray intersection. Include every
    # source vertex angle, preserving the original piecewise-linear boundary.
    def prepare(p):
        q=p-center; t=np.mod(np.arctan2(q[:,1],q[:,0]),2*np.pi); i=int(np.argmin(t))
        t=np.roll(t,-i); q=np.roll(q,-i,axis=0)
        if np.any(np.diff(t)<=1e-12): return None
        return np.r_[t,t[0]+2*np.pi],np.vstack([q,q[0]])
    aa,bb=prepare(a),prepare(b)
    if aa is None or bb is None: return None
    u=np.sort(np.r_[aa[0][:-1],bb[0][:-1],np.linspace(0,2*np.pi,65)[:-1]])
    u=u[np.r_[True,np.diff(u)>1e-11]]
    def ray(data):
        t,q=data; w=np.where(u<t[0],u+2*np.pi,u); i=np.clip(np.searchsorted(t,w,side='right')-1,0,len(t)-2)
        p=q[i]; v=q[i+1]-p; d=np.c_[np.cos(u),np.sin(u)]; den=cross(d,v)
        if np.any(abs(den)<1e-12): return None
        return center+(cross(p,v)/den)[:,None]*d
    l,r=ray(aa),ray(bb)
    if l is None or r is None: return None
    i=int(np.argmax(np.linalg.norm(np.roll(l,-1,axis=0)-l,axis=1)))
    def cut(p):
        m=(p[i]+p[(i+1)%len(p)])/2
        return np.vstack([m,p[i+1:],p[:i+1],m])
    l,r=cut(l),cut(r)
    if not _cells_ok(l,r,minimum,maximum): return None
    actual=abs(signed_area(np.vstack([l,r[::-1]])))
    if abs(actual-target)>max(1e-7,target*1e-8): return None
    g=_guides(l,r,minimum,maximum)
    return None if g is None else (l,r,g,True,target,actual)

def _cut(p,i,t):
    t=float(t); n=len(p)
    if t<1e-8: q=np.roll(p,-i,axis=0); return np.vstack([q,q[0]])
    if t>1-1e-8: q=np.roll(p,-(i+1),axis=0); return np.vstack([q,q[0]])
    m=p[i]+t*(p[(i+1)%n]-p[i]); return np.vstack([m,p[i+1:],p[:i+1],m])

def ring_boundary_pair(a,b,minimum,maximum,nonzero):
    if abs(signed_area(a))<abs(signed_area(b)): a,b=b,a
    if nonzero and signed_area(a)*signed_area(b)>0: return None
    if not simple(a) or not simple(b) or boundary_contact(a,b) or not winding(a,b[0]): return None
    if signed_area(a)<0: a=a[::-1]
    if signed_area(b)<0: b=b[::-1]
    target=abs(signed_area(a))-abs(signed_area(b))
    if target<=0: return None
    z=_radial(a,b,minimum,maximum,target)
    if z is not None: return z
    # Non-star-shaped loops: try a small number of seams on the outer rail,
    # with a nearest-point seam on the inner rail. Never change the boundary.
    if len(a)+len(b)>1800: return None
    va=np.roll(a,-1,axis=0)-a; vb=np.roll(b,-1,axis=0)-b
    # Sample distributed locations and the longest edges.
    ids=np.unique(np.r_[np.linspace(0,len(a)-1,8,dtype=int),np.argsort(np.linalg.norm(va,axis=1))[-4:]])
    seams=[]
    for i in ids:
        q=a[i]+.5*va[i]; t=np.clip(np.sum((q-b)*vb,axis=1)/np.maximum(np.sum(vb*vb,axis=1),1e-24),0,1)
        d=np.linalg.norm(q-b-t[:,None]*vb,axis=1); j=int(np.argmin(d))
        if minimum<=d[j]<=maximum: seams.append((float(d[j]),int(i),j,float(t[j])))
    for _,i,j,t in sorted(seams)[:8]:
        z=_try_pair(_cut(a,i,.5),_cut(b,j,t),True,target,minimum,maximum)
        if z is not None: return z
    return None

def strip_boundary_pair(p,minimum,maximum):
    if len(p)<5 or len(p)>1600 or not simple(p): return None
    # Straight terminal cap candidates. A cap must be an actual input edge;
    # we do not invent a chord across rounded ends and lose their area.
    e=np.roll(p,-1,axis=0)-p; lengths=np.linalg.norm(e,axis=1); unit=e/np.maximum(lengths[:,None],1e-15)
    prev=np.roll(unit,1,axis=0); nxt=np.roll(unit,-1,axis=0)
    turn1=abs(cross(prev,unit)); turn2=abs(cross(unit,nxt)); opp=-np.sum(prev*nxt,axis=1)
    eligible=np.flatnonzero((lengths>=minimum-1e-8)&(lengths<=maximum+1e-8)&(turn1>.38)&(turn2>.38)&(opp>.25))
    if len(eligible)<2: return None
    score=turn1+turn2+opp
    eligible=eligible[np.argsort(-score[eligible])[:16]]
    total=lengths.sum(); pairs=[]; n=len(p)
    for ii,i in enumerate(eligible):
        for j in eligible[:ii]:
            i0,j0=sorted([int(i),int(j)])
            a=lengths[i0+1:j0].sum(); b=total-a-lengths[i0]-lengths[j0]
            if min(a,b)<1.25*max(lengths[i0],lengths[j0]): continue
            pairs.append((float(score[i0]+score[j0]-abs(a-b)/max(a,b)),i0,j0))
    target=abs(signed_area(p))
    for _,i,j in sorted(pairs,reverse=True)[:24]:
        l=p[i+1:j+1]; r=np.vstack([p[j+1:],p[:i+1]])[::-1]
        if min(len(l),len(r))<2: continue
        z=_try_pair(l,r,False,target,minimum,maximum)
        if z is not None: return z
    return None

def general_column(rings,minimum,maximum,nonzero=False):
    from .geometry_first import clean,_classic_column
    rr=[collinear_vertices(clean(p)) for p in rings]
    if len(rr)==1 and len(rr[0])==4: return _classic_column(rr,minimum,maximum,nonzero)
    if len(rr)==2: return ring_boundary_pair(*rr,minimum,maximum,nonzero)
    if len(rr)==1: return strip_boundary_pair(rr[0],minimum,maximum)
    return None
