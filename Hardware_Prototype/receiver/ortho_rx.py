"""Four-antenna real orthogonal STC. Preamble and pilots set synchronization.
Data decisions use the joint weighted distance on OFDM subcarriers.
"""
import os, sys, binascii
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
# tsc_lib.py and wifi_rx.py come from the TScatter repository (clone it next to this one, or set TSCATTER_RX);
# ../tag holds the tag ROM generators (xlbank, xlwords) that give the expected bits.
TSCATTER_RX = os.environ.get("TSCATTER_RX", os.path.join(HERE, "..", "..", "..", "21NSDI_TScatter", "Hardware_Prototype", "receiver"))
for p in (TSCATTER_RX, os.path.join(HERE, "..", "tag")):
    sys.path.insert(0, os.path.abspath(p))
import tsc_lib
from wifi_rx import LTF_T, LTF64

FS = 20e6
F_SRC = 2437e6
# ---- the excitation frame ----
PSDU = open(os.path.join(HERE, "esp_psdu.bin"), "rb").read()
SCR7 = [0, 0, 0, 1, 1, 0, 1]                              # the ESP32 starts its scrambler in the same state every frame
def payload(index):
    # Match the firmware's vendor IEs. Timestamp and FCS are not used for tag data.
    buf=bytearray(PSDU)
    seed=(0x2545F491 ^ (index*0x9e3779b9)) & 0xffffffff
    k=71
    while k+6<=1496:
        assert buf[k]==221
        end=k+2+buf[k+1]
        for i in range(k+6,end):
            seed ^= (seed<<13)&0xffffffff
            seed ^= seed>>17
            seed ^= (seed<<5)&0xffffffff
            buf[i]=seed&255
        k=end
    return bytes(buf)
assert payload(0)==PSDU
BANK = np.stack([tsc_lib.tx_symbols(payload(i), 6, SCR7) for i in range(4)])
NSYM = BANK.shape[1]
UNK = np.arange((16 + 8 * 24) // 24, (16 + 8 * 32 + 6 - 1) // 24 + 1)   # symbols that carry the 8-byte timestamp
K64 = np.fft.fftfreq(64) * 64
# ---- the tag's packet: 7 blocks x 64 slots of 4 us; per block 16 reference slots, then 12 groups of 4 slots ----
NBLK, NSLOT, SLOT = 7, 64, 80                             # 80 samples = 4 us


def signs(n):
    return 1. - 2. * ((np.array(n)[..., None] >> np.arange(3, -1, -1)) & 1)


TRAIN = signs([0, 0, 0, 0, 5, 3, 9, 12, 6, 10, 0, 15, 3, 5, 6, 0])      # [16 slots, 4 tag antennas]
T = np.c_[np.ones(16), TRAIN]
PINV = np.linalg.pinv(T)
_a, _b, _c, _d = signs(np.arange(16)).T
CODE = np.array([[_a, _b, _c, _d], [-_b, _a, -_d, _c], [-_c, _d, _a, -_b], [-_d, -_c, _b, _a]]).transpose(2, 0, 1)  # [word, slot, antenna]
assert np.allclose(CODE @ CODE.transpose(0,2,1),4*np.eye(4))
WORD = b"VMS1" + binascii.crc_hqx(b"VMS1", 65535).to_bytes(2, "big")     # the tag's 48-bit test word in every block
WORD_NIB = np.array([int(c, 16) for c in WORD.hex()])
G = 8                                                     # samples dropped at each end of a slot


def find_packets(x, thr_db=8.0, step=40):
    """Start samples of bursts that last exactly one frame (2.00-2.06 ms), on one antenna. step = samples per 2 us."""
    p = (x.real ** 2 + x.imag ** 2)[: len(x) // step * step].reshape(-1, step).mean(1)      # 2 us steps
    fl = np.percentile(p, 20)
    on = p > fl * 10 ** (thr_db / 10)
    # close gaps shorter than 40 us (tag slots where the four antennas cancel)
    e = np.flatnonzero(np.diff(np.r_[0, on.astype(np.int8), 0])); st, en = e[0::2], e[1::2]
    if not len(st): return st, fl
    keep = np.r_[True, st[1:] - en[:-1] > 20]
    st = st[keep]; en = en[np.r_[keep[1:], True]]
    ok = (en - st >= 1000) & (en - st <= 1030)             # one frame is 2.02 ms on the air; a longer burst is merged with another transmitter's
    return st[ok] * step, fl


def _preamble(x, n0):
    """coarse CFO (L-STF) and its correlation; x starts being visible near n0"""
    a = x[n0 + 16:n0 + 144]
    return np.vdot(a[:-16], a[16:])


def decode(xs, n0s, **kw):
    """xs: 4 arrays (one per antenna, 20 MS/s); n0s: approximate first sample of the frame on each antenna."""
    segs = []
    for x, n0 in zip(xs, n0s):
        if n0 < 400 or n0 + 41500 > len(x): return dict(ok=False)
        segs.append(x[n0 - 400:n0 + 41500])
    return decode_segs(segs, **kw)


def identify_bank(z0, valid):
    # Only the reference slots carry this index. Never use data decisions or CRCs.
    cost=np.zeros(4)
    for j,U in enumerate(PILOTS):
        for r in range(z0.shape[-1]):
            m=valid[:,r]
            y=z0[m,r]
            A=U[m]
            cost[j]+=np.linalg.norm(y-A@np.linalg.lstsq(A,y,rcond=None)[0])**2
    return int(np.argmin(cost)),cost.tolist()

def decode_segs(segs, carrier=None, view=False, banks=False):
    """segs: one array per antenna (20 MS/s), the frame starting near sample 400, at least 41,900 samples.
    carrier: the source's carrier offset in Hz measured on earlier frames (None: search +-14 kHz around the preamble's)."""
    R = len(segs); out = dict(ok=False)
    segs = [np.asarray(s, np.complex128) for s in segs]
    # 1. preamble. All four antennas share one reference clock, so they see one carrier offset.
    cfo1 = np.angle(sum(np.vdot(s[416:528], s[432:544]) for s in segs)) * FS / (2 * np.pi * 16)
    n = np.arange(1000); t1s = []; c2 = 0
    for s in segs:
        y = s[:1000] * np.exp(-2j * np.pi * cfo1 / FS * n)
        c = np.abs(np.correlate(y[440:860], LTF_T, "valid")); cc = c[:-64] + c[64:]
        t1 = 440 + int(np.argmax(cc)); t1s.append(t1)
        c2 = c2 + np.vdot(y[t1:t1 + 64], y[t1 + 64:t1 + 128])
    cfo_pre = cfo1 + np.angle(c2) * FS / (2 * np.pi * 64)
    # The source's carrier is still settling during its preamble: the preamble's estimate can be several kHz away from
    # the offset of the rest of the frame. Use the offset tracked over earlier frames when there is one.
    cfo = cfo_pre if carrier is None else carrier
    ep = cfo / F_SRC                                       # the source's crystal sets its carrier and its sample clock
    # 2. what each antenna would receive with the tag's four antennas at phase 0, 3. slot statistics
    u = (224 + 80 * np.arange(NSYM)) / (1 + ep); iu = np.floor(u).astype(int); du = u - iu
    ramp = np.exp(-2j * np.pi * K64[None, :] * du[:, None] / 64)
    used = LTF64 != 0; L = np.where(used, LTF64, 1)
    acs = []; bcs = []; snr = []; pw = []; rho = []; Hs = []; nvs = []
    # Select one of four pre-shared excitations using data tones in the tag
    # reference intervals. No decoded tag bits or CRC are used in this choice.
    probe=np.concatenate([np.arange(2,12)+64*i for i in range(1,7)])
    tone=np.flatnonzero(used & (np.abs(K64)<22) & ~np.isin(abs(K64),[7,21]))
    score=np.zeros(4)
    for s,t1 in zip(segs[2:],t1s[2:]):
        ix=t1+iu[probe,None]+np.arange(64)
        yf=np.fft.fft(s[ix]*np.exp(-2j*np.pi*cfo/FS*ix),axis=1)[:,tone]
        h=np.fft.fft(s[t1:t1+64]*np.exp(-2j*np.pi*cfo/FS*np.arange(64)))[tone]/L[tone]
        known=BANK[:,probe][:,:,tone]*ramp[probe][:,tone]*h
        score+=np.sum(abs(np.sum(yf*known.conj(),axis=2))**2,axis=1)
    variant=int(score.argmax())
    XD=BANK[variant]
    out.update(variant=variant,source_ratio=float(score.max()/(np.sort(score)[-2]+1e-30)))
    for s, t1 in zip(segs, t1s):
        m = np.arange(len(s) - t1 + 200)
        lt = s[t1:t1 + 128] * np.exp(-2j * np.pi * cfo_pre / FS * np.arange(200, 328))
        y = s[t1 - 200:] * np.exp(-2j * np.pi * cfo / FS * m)                       # index 200 = first L-LTF symbol
        Y1 = np.fft.fft(lt[:64]); Y2 = np.fft.fft(lt[64:])
        H = np.where(used, (Y1 + Y2) / 2 / L, 0)
        nv = np.mean(np.abs(Y1 - Y2)[used] ** 2) / 2
        snr.append(10 * np.log10(np.mean(np.abs(H[used]) ** 2) / max(nv, 1e-30)))
        pw.append(10 * np.log10(np.mean(np.abs(lt) ** 2) + 1e-30)); Hs.append(H); nvs.append(nv)
        sym = np.fft.ifft(H[None, :] * XD * ramp, axis=1)
        sym[UNK] = 0                                       # the timestamp's symbols are unknown: leave them out
        sym = np.concatenate([sym[:, 48:], sym], axis=1)   # cyclic prefix
        ref = np.zeros(len(y), complex)
        ref[200 + iu[:, None] - 16 + np.arange(80)[None, :]] = sym
        p = np.conj(ref) * y; e = np.abs(ref) ** 2
        f0 = 200 + iu[0]                                   # first data symbol: the tag is still at phase 0 there
        rho.append(abs(p[f0:f0 + 64].sum()) / np.sqrt(e[f0:f0 + 64].sum() * np.sum(np.abs(y[f0:f0 + 64]) ** 2) + 1e-30))
        acs.append(np.concatenate([[0], np.cumsum(p)])); bcs.append(np.concatenate([[0], np.cumsum(e)]))
    out.update(cfo_pre=float(cfo_pre), snr=[float(q) for q in snr], pow=[float(q) for q in pw], rho=float(np.mean(rho)), t1=[int(t) for t in t1s])
    if np.mean(rho) < 0.5: return out                      # not the source's frame

    def stats(ix):                                         # ix: slot starts relative to the first L-LTF symbol
        z = []; e = []
        for ac, bc in zip(acs, bcs):
            en = bc[ix + 200 + SLOT - G] - bc[ix + 200 + G]
            z.append((ac[ix + 200 + SLOT - G] - ac[ix + 200 + G]) / (en + 1e-30)); e.append(en)
        return np.stack(z, -1), np.stack(e, -1)

    # 4. where do the tag's slots start, and what carrier offset is left? Use the reference slots of blocks 1..6 only.
    shifts = np.arange(150, 700, 4)
    ids = shifts[:, None, None] + (1 + np.arange(NBLK - 1))[None, :, None] * NSLOT * SLOT + np.arange(16)[None, None, :] * SLOT
    v, _ = stats(ids)                                      # [shift, 6, 16, R]
    dfs = np.arange(-14000, 14001, 1000.0) if carrier is None else np.arange(-3000, 3001, 1000.0)
    rot = np.exp(-2j * np.pi * dfs[:, None] * 4e-6 * np.arange(16)[None, :])
    vv = v[None] * rot[:, None, None, :, None]             # [offset, shift, 6, 16, R]
    Hf = PINV @ vv
    err = np.sum(np.abs(vv - T @ Hf) ** 2, axis=(2, 3, 4)); fit = np.sum(np.abs(TRAIN @ Hf[..., 1:, :]) ** 2, axis=(2, 3, 4))
    q = fit / (err + 1e-30); bi, bs = np.unravel_index(int(np.argmax(q)), q.shape)
    s0 = int(shifts[bs]); df = float(dfs[bi]); fit_db = float(10 * np.log10(q[bi, bs]))
    out.update(s0=s0, fit=fit_db)
    z, en = stats(s0 + np.arange(NBLK * NSLOT).reshape(NBLK, NSLOT) * SLOT)       # [7, 64, R]
    z = z * np.exp(-2j * np.pi * df * 4e-6 * np.arange(NBLK * NSLOT).reshape(NBLK, NSLOT))[:, :, None]
    full = np.median(en, axis=(0, 1))
    good = en[:, :16] > 0.5 * full                         # reference slots not hit by the unknown symbols

    bank, costs = identify_bank(z[0,:16],good[0]) if banks else (0,[])
    T0 = PILOTS[bank]
    out.update(tag_bank=bank if banks else None, pilot_cost=costs)
    def chan(zz):
        Hh = np.zeros((NBLK, 5, R), complex)
        for b in range(NBLK):
            for r in range(R):
                m = good[b, :, r]
                U=T if b else T0
                Hh[b, :, r] = PINV @ zz[b, :16, r] if m.all() and U is T else np.linalg.lstsq(U[m], zz[b, :16, r][m], rcond=None)[0]
        return Hh
    Hh = chan(z)
    hp = Hh[:, 1:, :]
    w = np.angle(np.vdot(hp[:-1], hp[1:])) / NSLOT         # what is still left, in radians per slot
    z = z * np.exp(-1j * w * (np.arange(NSLOT) - 7.5))[None, :, None]
    Hh = chan(z); hp = Hh[:, 1:, :]
    fitted=T @ Hh
    fitted[0]=T0 @ Hh[0]
    res = np.where(good, np.abs(z[:, :16] - fitted) ** 2, 0)
    nvar = res.sum(axis=(0, 1)) / np.maximum(good.sum(axis=(0, 1)) - 5 * NBLK, 1)   # noise per antenna
    # power in the reference slots that the tag's known pattern does not explain, per block, against the preamble's noise
    expn = np.where(good, (np.array(nvs)[None, None, :] / 64) / (en[:, :16] + 1e-30), 0)
    excess = 10 * np.log10(res.sum(axis=(1, 2)) / (expn.sum(axis=(1, 2)) * 11 / 16 + 1e-30))
    carrier_now = cfo + df + w * 250000 / (2 * np.pi)
    # 5. Re-extract CP-free FFT windows at the OFDM boundaries. Each
    # slot spans one symbol. Index 216 means 8 samples before its useful part.
    offset=int(np.rint((s0-216)/80))
    if offset<0 or offset>6:
        out['sync_miss']=True
        return out
    idx=offset+np.arange(NBLK*NSLOT)
    pos=(224+80*idx)/(1+carrier_now/F_SRC)
    sample=np.floor(pos).astype(int)
    frac=pos-sample
    idx64=sample[:,None]+np.arange(64)
    tone_obs=[]; sigma=[]
    for r,(s,t1,h) in enumerate(zip(segs,t1s,Hs)):
        # Both X300 ports sample 10 MHz. Do not count interpolated outer bins.
        k=np.flatnonzero(used & (np.abs(K64)<(13 if r<2 else 27)))
        Y=np.fft.fft(s[t1+idx64]*np.exp(-2j*np.pi*carrier_now/FS*idx64),axis=1)[:,k]
        Y*=np.exp(2j*np.pi*frac[:,None]*K64[k]/64)
        # LTF scalar MMSE equalization per receive branch and tone.
        eq=h[k].conj()/(abs(h[k])**2+max(nvs[r],1e-18))
        Z=(Y*eq)/XD[idx][:,k]
        tone_obs.append(Z.reshape(NBLK,64,-1))
        sigma.append(max(nvs[r],1e-18)*abs(eq)**2)
    Z=np.concatenate(tone_obs,axis=2)
    floor=np.concatenate(sigma)
    H=np.empty((NBLK,5,Z.shape[-1]),complex)
    resid=np.zeros((NBLK,Z.shape[-1]))
    for b in range(NBLK):
        valid=~np.isin(idx.reshape(NBLK,64)[b,:16],UNK)
        U=(T if b else T0)[valid]
        if np.linalg.matrix_rank(U)<5: return out
        Rf=Z[b,:16][valid]
        H[b]=np.linalg.pinv(U)@Rf
        resid[b]=np.sum(abs(Rf-U@H[b])**2,axis=0)/(len(U)-5)
    weight=1/np.maximum(resid+floor[None,:],1e-10)
    D=(Z[:,16:]-H[:,:1]).reshape(NBLK,12,4,-1)
    dist=joint_ml(D,H[:,1:],weight)
    nib=dist.argmin(axis=-1)
    bits=((nib[:,:,None]>>np.arange(3,-1,-1))&1)
    raw = ["".join("%x" % k for k in line) for line in nib]
    crc = [binascii.crc_hqx(bytes.fromhex(r[:8]), 65535) == int(r[8:], 16) for r in raw]
    expected=(WORD_BITS if banks=="words" else BANK_BITS)[bank] if banks else EXP_BITS[None]
    berr = (bits != expected).sum(axis=(1, 2))
    carrier_now = cfo + df + w * 250000 / (2 * np.pi)
    out.update(ok=True, cfo=float(cfo), carrier=float(carrier_now), raw=raw, crc=[bool(c) for c in crc],
               bit_errors=[int(e) for e in berr], errors=int(berr.sum()), sinr=float(10*np.log10(np.mean(weight*np.sum(abs(H[:,1:])**2,axis=1))+1e-20)),
               excess=[round(float(e), 1) for e in excess])
    if view:
        # One actual reference block for the channel and modulation panels.
        hn=H[0,1:][:,[1,25,49,101]]
        out["view"]=dict(hmag=(20*np.log10(abs(hn)+1e-12)).round(1).tolist(),
                         hph=np.angle(hn).round(2).tolist(),zabs=np.round(abs(z[0]).T,3).tolist(),
                         scores=np.round(dist[0],4).tolist(),nib=nib.tolist(),variant=variant,tag_bank=out["tag_bank"],pilots=PILOT_MASKS[bank])
        if banks=="words":
            per=[]
            for j in range(NBLK):
                hj=H[j,1:][:,[1,25,49,101]]
                per.append(dict(hmag=(20*np.log10(abs(hj)+1e-12)).round(1).tolist(),
                                hph=np.angle(hj).round(2).tolist(),zabs=np.round(abs(z[j]).T,3).tolist(),
                                scores=np.round(dist[j],4).tolist()))
            out["view"]=dict(per=per,nib=nib.tolist(),variant=variant,tag_bank=bank,pilots=PILOT_MASKS[bank])
    return out

def joint_ml(data,channel,weight):
    # Direct evaluation of every candidate. The expansion avoids a
    # [block,group,candidate,slot,tone] residual array.
    pred=np.einsum("cta,bar->bctr",CODE,channel)
    energy=np.einsum("bctr,br->bc",abs(pred)**2,weight)
    received=np.einsum("bgtr,br->bg",abs(data)**2,weight)
    cross=(data*weight[:,None,None,:]).reshape(len(data),12,-1)@pred.conj().reshape(len(data),16,-1).transpose(0,2,1)
    return np.maximum(0.,energy[:,None,:]+received[:,:,None]-2*cross.real)

EXP_BITS = ((WORD_NIB[:, None] >> np.arange(3, -1, -1)) & 1)
from xlbank.generate import ROWS, encoded
from xlwords.generate import ROWS as SHORT_ROWS
WORD_BITS=np.array([[np.unpackbits(np.frombuffer(encoded(w),dtype=np.uint8)).reshape(12,4) for w in row] for row in SHORT_ROWS])
BANK_BITS=np.array([[np.unpackbits(np.frombuffer(encoded(w),dtype=np.uint8)).reshape(12,4) for w in row] for row in ROWS])
PILOT_MASKS=[]
PILOTS=[]
for j in range(4):
    masks=[0,0,0,0,5,3,9,12,6,10,0,15,3,5,6,0]
    for i,flag in enumerate((j&1,j>>1,(j&1)^(j>>1))):
        if flag: masks[13+i]^=15
    PILOT_MASKS.append(masks)
    PILOTS.append(np.c_[np.ones(16),signs(masks)] if j else T)

