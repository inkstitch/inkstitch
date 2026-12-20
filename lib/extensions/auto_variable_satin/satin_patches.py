"""Recover elongated leftover patches with parallel satin sections, in mm."""
import numpy as np

def recover(cols,source,remaining,origin,step,minimum,maximum,stats):
    from .satin_core import trace_mask,polygon_footprint,valid_column
    from .boundary_pairing import signed_area,_cells_ok
    if step>.065 or not cols:return
    contours=trace_mask(remaining,origin,step)
    added=pixels=0
    for p in sorted(contours,key=lambda p:-abs(signed_area(p))):
        area=abs(signed_area(p))
        if area<.12:break
        if area>4 or np.ptp(p,0).max()>6 or len(p)>600:continue
        if added>=48:break
        a=p-origin
        axis=np.linalg.eigh(np.cov(a.T))[1][:,-1]
        theta=np.arctan2(axis[1],axis[0])
        best=None
        for angle in theta+np.deg2rad([0,-10,10,-20,20,-30,30,-45,45,-60,60,90]):
            u=np.array([np.cos(angle),np.sin(angle)])
            v=np.array([-u[1],u[0]])
            x=p@u;y=p@v
            xn=np.roll(x,-1);yn=np.roll(y,-1)
            sections=[]
            for h in np.arange(x.min()+step*.51,x.max(),max(.09,step*2)):
                ids=(x>h)!=(xn>h)
                hits=np.sort(y[ids]+(yn[ids]-y[ids])*(h-x[ids])/(xn[ids]-x[ids]))
                if len(hits)>2 and len(hits)%2==0:
                    hits=hits.reshape(-1,2)
                    hits=hits[np.argmax(hits[:,1]-hits[:,0])]
                if len(hits)!=2 or not minimum<=hits[1]-hits[0]<=maximum:
                    sections.append(None)
                else:sections.append(h*u+hits[:,None]*v)
            start=0
            for i,z in enumerate(sections+[None]):
                if z is not None:continue
                run=sections[start:i];start=i+1
                if len(run)<5:continue
                l,r=np.array(run).transpose(1,0,2)
                length=(l[-1]-l[0])@u
                if length<max(.45,np.median(np.linalg.norm(r-l,axis=1))*.8):continue
                if not valid_column(l,r) or not _cells_ok(l,r,minimum,maximum):continue
                for inset in (0.,step*.6,step):
                    if inset and not _cells_ok(l+v*inset,r-v*inset,minimum,maximum):continue
                    mask,sl=polygon_footprint(np.vstack([l+inset*v,r[::-1]-inset*v]),origin,step,source.shape)
                    gain=int((mask&remaining[sl]).sum())
                    if gain*step**2<max(.10,.37*area) or gain<.97*mask.sum():continue
                    if (mask&~source[sl]).any():continue
                    if best is None or gain>best[0]:best=gain,l+v*inset,r-v*inset,mask,sl
        if best:
            gain,l,r,mask,sl=best
            cols.append((l,r));remaining[sl]&=~mask
            added+=1;pixels+=gain
    recover_runs(cols,remaining,origin,step,minimum,maximum,stats)
    if stats is not None:
        stats['recovered satin patches']=stats.get('recovered satin patches',0)+added
        stats['patch area mm2']=round(stats.get('patch area mm2',0)+pixels*step**2,5)


def recover_runs(cols,remaining,origin,step,minimum,maximum,stats):
    """Trace contiguous spans directly on the unclaimed grid. Split at
    discontinuities and re-evaluate after each accepted set of strips."""
    from .satin_core import trace_mask,polygon_footprint,valid_column
    from .boundary_pairing import signed_area,_cells_ok
    added=pixels=0
    for phase in range(7):
        before=added
        contours=sorted(trace_mask(remaining,origin,step),key=lambda p:-abs(signed_area(p)))
        for p in contours:
            area=abs(signed_area(p))
            if area<.115 or added>=80:break
            if area>100 or np.ptp(p,0).max()>90:continue
            lo=np.maximum(0,np.rint((p.min(0)-origin)/step+.5).astype(int))
            hi=np.minimum(remaining.shape[::-1],np.rint((p.max(0)-origin)/step+.5).astype(int))
            if min(hi-lo)*step<minimum or max(hi-lo)*step<.47:continue
            box=remaining[lo[1]:hi[1],lo[0]:hi[0]]
            region,sl=polygon_footprint(p,origin+lo*step,step,box.shape)
            patch=np.zeros_like(box);patch[sl]=region
            patch &= box
            best=None
            for axis,grid in enumerate((patch.T,patch)):
                tracks=[]; active=[]
                for i,row in enumerate(grid):
                    active=[t for t in active if t[-1][0]==i-1]
                    edges=np.flatnonzero(np.diff(np.r_[False,row,False]))
                    for a,b in edges.reshape(-1,2):
                        if (b-a)*step<minimum:continue
                        match=None;score=0
                        for track in reversed(active):
                            j,x,y=track[-1]
                            if i-j!=1:continue
                            overlap=min(b,y)-max(a,x)
                            if overlap>score and overlap>=.35*min(y-x,b-a):
                                match=track;score=overlap
                        if match is None:
                            tracks.append([(i,a,b)])
                            active.append(tracks[-1])
                        else:match.append((i,a,b))
                for track in tracks:
                    if len(track)*step<.47:continue
                    ix,a,b=np.array(track,dtype=float).T
                    # Limit excursions at side branches using a local median.
                    def median(t):
                        return np.median(np.lib.stride_tricks.sliding_window_view(np.pad(t,4,mode='edge'),9),axis=1)
                    x=np.maximum(a,median(a)-1); y=np.minimum(b,median(b)+1)
                    for left,right in [(x,y),(np.maximum(x,median(x)),np.minimum(y,median(y)))]:
                        widths=(right-left)*step
                        good=(widths>=minimum)&(widths<=maximum)
                        jumps=np.maximum(abs(np.diff(left)),abs(np.diff(right)))>max(3,.19/step)
                        splits=np.flatnonzero(jumps|~good[:-1]|~good[1:])+1
                        for run in np.split(np.arange(len(ix)),splits):
                            if len(run)<5 or len(run)*step<max(.47,.80*np.median(widths[run])):continue
                            if not good[run].all():continue
                            count=widths[run].sum()*step
                            if count<.10 or (best and count<=best[0]):continue
                            u=ix[run].copy();u[0]-=.45 if phase==0 else .01;u[-1]+=.45 if phase==0 else .01
                            def rail(h):
                                pts=np.column_stack([u,h[run]-.5])
                                return origin+step*(lo+(pts[:,::-1] if axis else pts))
                            l,r=rail(left),rail(right)
                            if not _cells_ok(l,r,minimum,maximum) or not valid_column(l,r):continue
                            m,s=polygon_footprint(np.vstack([l,r[::-1]]),origin,step,remaining.shape)
                            if (m&~remaining[s]).any() or m.sum()*step**2<.10:continue
                            best=count,l,r,m,s
            if best:
                _,l,r,m,s=best
                cols.append((l,r));remaining[s]&=~m
                pixels+=int(m.sum());added+=1
        if before==added and phase:break
    if stats is not None:
        stats['continuous strips']=stats.get('continuous strips',0)+added
        stats['strip area mm2']=round(stats.get('strip area mm2',0)+pixels*step**2,5)
