"""Check block files against the raw data. Run from the repository root:

    python3 scripts/check_output.py --sample 60,139,282 --blocks 0-282

--sample: 300 nodes of each listed block are recalculated independently from packed Hs/Tp.
--blocks: range, NaN mask, file count and monthly totals are checked for 1981, 2004 and 2025.
"""
import argparse,csv,os,sys,yaml,numpy as np,netCDF4 as nc,xarray as xr
from xarray.backends import NetCDF4BackendEntrypoint as ENGINE
p=argparse.ArgumentParser(); p.add_argument('--sample',required=True); p.add_argument('--blocks',required=True); A=p.parse_args()
lo,hi=map(int,A.blocks.split('-'))
c=yaml.safe_load(open('config/hindcast.yaml')); O=c['output_root']; B=c['node_block']
P={v:{int(r['year']):r['path'] for r in csv.DictReader(open(f'config/{v}_manifest.csv'))} for v in('hs','tp')}
dep=nc.Dataset(c['depth_file'])['depth'][:].data
def raw(v,y,s):
    x=nc.Dataset(P[v][y])[v]; x.set_auto_maskandscale(False); q=x[:,s]; f=q==65535; q=q.astype('i4'); q[f]=0; return q
def path(k,b,y=None):
    a=b*B; t=f'nodes_{a:07d}_{a+B:07d}.nc'; return f'{O}/{k}/'+(f'thresholds_{t}' if y is None else f'fractions_{y}_{t}')
def f(k,b,y=None): 
    return xr.open_dataset(path(k,b,y),engine=ENGINE)
want=[path('thresholds',b) for b in range(lo,hi+1)]+[path(k,b,y) for k in('daily','monthly') for b in range(lo,hi+1) for y in range(1981,2026)]
absent=[w for w in want if not os.path.exists(w)]; print('files expected',len(want),'missing',len(absent),absent[:3])
if absent: sys.exit(1)
for b in map(int,A.sample.split(',')):
    s=slice(b*B+2000,b*B+2300); deep=dep[s]>1; H=[raw('hs',y,s) for y in range(1981,2026)]
    full=np.concatenate(H); base=np.concatenate(H[20:40]); T=f('thresholds',b); o=slice(2000,2300); Q={}
    for g,x in(('full',full),('2001_2020',base)):
        for n,z in zip(('p10_','p90_'),np.quantile(x,[.1,.9],axis=0)):
            Q[n+g]=z; np.testing.assert_allclose(T[n+g].values[o],np.where(deep,z/1000,np.nan),atol=1e-12)
    for y in (1988,2025):
        h=H[y-1981]; t=raw('tp',y,s); D=f('daily',b,y); M=f('monthly',b,y)
        E={f'hs_gt_{k}':h>v for k,v in {'1p1':1100,'1p5':1500,'2p5':2500,'4p0':4000,'7p0':7000}.items()}
        E['tp_gt_11_hs_gt_1']=(t>11000)&(h>1000); E['tp_gt_14_hs_gt_0p5']=(t>14000)&(h>500)
        for g in('full','2001_2020'): E['hs_lt_p10_'+g]=h<Q['p10_'+g]-1e-6; E['hs_gt_p90_'+g]=h>Q['p90_'+g]+1e-6
        mon=D.day.dt.month.values
        for n,m in E.items():
            w=m.reshape(len(h)//24,24,-1).sum(1)/24; w[:,~deep]=np.nan
            np.testing.assert_allclose(D[n].values[:,o],w,atol=1e-6); np.testing.assert_allclose(M[n].values[:,o],np.stack([w[mon==k].sum(0) for k in range(1,13)]),atol=1e-4)
        print('block',b,y,'matches raw data: 300 nodes,',deep.sum(),'deep,',len(mon),'days')
bad=0
for b in range(lo,hi+1):
    deep=dep[b*B:(b+1)*B]>1
    for y in (1981,2004,2025):
        D=f('daily',b,y); M=f('monthly',b,y)
        for v in D.data_vars:
            if v=='depth': continue
            x=D[v].values; n=np.isnan(x); n=n if n.ndim==2 else n[None]
            ok=(n==~deep).all()
            if D[v].dims[0]=='day': ok&=np.nanmin(x)>=0 and np.nanmax(x)<=1 and np.allclose(np.nansum(x,0),np.nansum(M[v].values,0),atol=1e-2)
            bad+=not ok
print(f'range/NaN/monthly-total problems, blocks {A.blocks}, 3 years:',bad)
sys.exit(bool(bad))
