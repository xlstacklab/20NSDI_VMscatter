"""Offline checks. Run in the Ubuntu live folder with optional <dump.npz> argument."""
import sys
import numpy as np
from scipy.signal import resample_poly
import ortho_rx as rx

def verify_math():
    rng=np.random.default_rng(105)
    C=rx.CODE
    assert np.allclose(C@C.transpose(0,2,1),4*np.eye(4))
    assert all(np.linalg.matrix_rank(c-d)==4 for i,c in enumerate(C) for d in C[:i])
    h=rng.normal(size=(7,4,152))+1j*rng.normal(size=(7,4,152))
    ids=np.arange(84).reshape(7,12)%16
    y=C[ids]@h[:,None]
    w=rng.uniform(.1,1,(7,152))
    assert np.array_equal(rx.joint_ml(y,h,w).argmin(-1),ids)
    y+=rng.normal(size=y.shape)+1j*rng.normal(size=y.shape)
    dist=rx.joint_ml(y,h,w)
    for b,g in np.ndindex(7,12):
        direct=np.sum(abs(y[b,g]-C@h[b])**2*w[b],axis=(1,2))
        np.testing.assert_allclose(dist[b,g],direct)
    assert len(rx.find_packets(np.zeros(50000))[0])==0
    print('All 16 codewords orthogonal, all 120 differences full rank, all 1344 distances verified.')

def replay(path):
    with np.load(path) as f:
        b=f['b']; x=f['x']
    runs=[]
    for mode in ['current','previous mapping','fixed Wi-Fi template']:
        original=rx.CODE.copy(); bank=rx.BANK.copy()
        if mode=='previous mapping':
            rx.CODE[:,2,[1,3]] *= -1
            rx.CODE[:,3,[0,2]] *= -1
        elif mode=='fixed Wi-Fi template':
            rx.BANK[:]=bank[0]
        rows=[]
        try:
            for i in range(len(b)):
                u=resample_poly(x[i],2,1,axis=1)
                rows.append(rx.decode_segs([*u,*b[i]]))
        finally:
            rx.CODE[:]=original;rx.BANK[:]=bank
        runs.append(rows)
    # Same inputs for every test. No rejection based on decoded bits.
    selected=[i for i,r in enumerate(runs[0]) if r['ok'] and r['rho']>=.9 and r['fit']>=10 and max(r['excess'])<25]
    print("replay frames",len(selected),"of",len(b))
    for name,rows in zip(['current','previous mapping','fixed template'],runs):
        rr=[rows[i] for i in selected if rows[i]['ok']]
        print(name,'decoded',len(rr),'errors',sum(r['errors'] for r in rr),'checked',336*len(rr),
              'CRC passes',sum(sum(r['crc']) for r in rr),'of',7*len(rr))
    print("Wi-Fi payload order", [runs[0][i]['variant'] for i in selected])

if __name__=='__main__':
    verify_math()
    if len(sys.argv)>1:replay(sys.argv[1])

