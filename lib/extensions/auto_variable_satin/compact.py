"""Coalesce short intersecting stitch directions in compact satin details."""
import numpy as np


def compact_columns(cols,source,remaining,origin,step,minimum,maximum,stats=None):
    from .satin_core import polygon_footprint, valid_column
    from .boundary_pairing import _cells_ok
    if step>.065 or maximum<1.9 or len(cols)<3:return
    norm=lambda x:np.linalg.norm(x,axis=1)
    polys=[np.vstack([l,r[::-1]]) for l,r in cols]
    centers=np.array([p.mean(0) for p in polys])
    widths=np.array([max(norm(l-r)) for l,r in cols])
    seeds=[i for i,(l,r) in enumerate(cols) if widths[i]>=1.9 and
           norm(np.diff((l+r)/2,axis=0)).sum()<.72*widths[i]]
    used=set()
    for pos,i in enumerate(seeds):
        for j in seeds[pos+1:]:
            size=max(widths[i],widths[j])
            if i in used or j in used or np.linalg.norm(centers[i]-centers[j])>.84*size:continue
            both=np.vstack([polys[i],polys[j]])
            center=(both.min(0)+both.max(0))/2
            ids=[k for k in np.flatnonzero(norm(centers-center)<.78*size)
                 if k not in used and norm(polys[k]-center).max()<.79*size]
            if len(ids)<3 or not {i,j}.issubset(ids):continue
            combined=np.vstack([polys[k] for k in ids])
            lo=np.maximum(0,np.floor((combined.min(0)-origin)/step).astype(int)-5)
            hi=np.minimum(source.shape[::-1],np.ceil((combined.max(0)-origin)/step).astype(int)+6)
            sl=np.s_[lo[1]:hi[1],lo[0]:hi[0]]
            base=origin+lo*step
            old=np.zeros_like(source[sl]);others=old.copy()
            for k,p in enumerate(polys):
                if (p.max(0)<base).any() or (p.min(0)>origin+hi*step).any():continue
                mask,box=polygon_footprint(p,base,step,old.shape)
                (old if k in ids else others)[box]|=mask
            old &= source[sl] & ~others
            if old.sum()*step**2<.45*size**2:continue
            target=old.copy()
            for _ in range(round(.32/step)):
                pad=np.pad(target,1)
                target |= remaining[sl] & (pad[1:-1,:-2]|pad[1:-1,2:]|pad[:-2,1:-1]|pad[2:,1:-1])
            pts=np.argwhere(target)[:,::-1]
            best=None
            for angle in np.arange(0,180,5):
                t=np.deg2rad(angle)
                u=np.array([np.cos(t),np.sin(t)])
                v=np.array([-u[1],u[0]])
                # Sample the original mask on parallel scanlines, retaining
                # only one continuous interval per section (no hole bridging).
                x=pts@u;y=pts@v
                h=np.linspace(x.min(),x.max(),max(6,round(np.ptp(x)*step/.095)+1))
                w=np.arange(y.min()-1,y.max()+1,.25)
                grid=np.rint(h[:,None,None]*u+w[None,:,None]*v).astype(int)
                a,b=grid.transpose(2,0,1)
                active=target[b.clip(0,target.shape[0]-1),a.clip(0,target.shape[1]-1)] & (a>=0)&(b>=0)&(a<target.shape[1])&(b<target.shape[0])
                spans=[]
                for row in active:
                    edges=np.flatnonzero(np.diff(np.r_[False,row,False])).reshape(-1,2)
                    if len(edges):
                        aa,bb=edges[np.argmax(edges[:,1]-edges[:,0])]
                        spans.append([w[aa]-.125,w[bb-1]+.125])
                    else:spans.append([0.,0.])
                spans=np.array(spans)
                ok=np.flatnonzero(np.diff(spans,axis=1).ravel()*step>=minimum)
                if len(ok)<6 or max(np.diff(ok))>1:continue
                spans=spans[ok]
                if abs(np.diff(spans,axis=0)).max()*step>.72:continue
                for smooth in (True,False):
                    z=spans.copy()
                    if smooth:z[1:-1]=(z[:-2]+2*z[1:-1]+z[2:])/4
                    l,r=(base+step*(h[ok,None,None]*u+z[:,:,None]*v)).transpose(1,0,2)
                    if not _cells_ok(l,r,minimum,maximum) or not valid_column(l,r):continue
                    p=np.vstack([l,r[::-1]])
                    mask,box=polygon_footprint(p,base,step,target.shape)
                    new=np.zeros_like(old);new[box]=mask
                    outside=(new&~target).sum()
                    missed=(old&~new).sum()
                    if outside*step**2>.045 or missed*step**2>.10 or new.sum()-outside<old.sum():continue
                    score=(target&~new).sum()+2*outside+missed+abs(np.diff(z,2,axis=0)).sum()*.25
                    if best is None or score<best[0]:best=score,l,r,new
            if best is None:continue
            _,l,r,new=best
            remaining[sl] |= old
            remaining[sl] &= ~new
            cols[i]=(l,r)
            polys[i]=np.vstack([l,r[::-1]])
            used.update(ids)
            for k in ids:
                if k!=i:cols[k]=None;polys[k]=polys[i]
            if stats is not None:stats['compact columns saved']=stats.get('compact columns saved',0)+len(ids)-1
    cols[:]=[c for c in cols if c is not None]
