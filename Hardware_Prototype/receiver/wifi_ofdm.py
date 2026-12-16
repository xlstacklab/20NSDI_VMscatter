"""802.11a/g (non-HT OFDM, 20 MHz) pieces the receiver needs, written from the 802.11 standard: the transmitter
model that turns the known Wi-Fi frame into its frequency-domain data symbols, and the L-LTF symbol."""
import numpy as np

USED = np.array([k for k in range(-26, 27) if k != 0])
PILOT_K = np.array([-21, -7, 7, 21]); PILOT_V = np.array([1.0, 1, 1, -1])
DATA_K = np.array([k for k in USED if k not in PILOT_K])
RATE = {6: (1, '1/2'), 9: (1, '3/4'), 12: (2, '1/2'), 18: (2, '3/4'), 24: (4, '1/2'), 36: (4, '3/4'), 48: (6, '2/3'), 54: (6, '3/4')}
NDBPS = {m: int(48 * nb * eval(cr)) for m, (nb, cr) in RATE.items()}
_LEV = {1: (np.array([-1.0, 1]), 1.0), 2: (np.array([-1.0, 1]), np.sqrt(2)),
        4: (np.array([-3.0, -1, 3, 1]), np.sqrt(10)), 6: (np.array([-7.0, -5, -1, -3, 7, 5, 1, 3]), np.sqrt(42))}   # index = bits as a number, first bit = MSB


def scr_seq(first7, n):
    s = [int(b) for b in first7]
    for k in range(7, 127): s.append(s[k - 7] ^ s[k - 4])
    return np.resize(np.array(s, np.uint8), n)


POLARITY = 1 - 2 * scr_seq([0, 0, 0, 0, 1, 1, 1], 127).astype(float)


def _interleave_idx(ncbps, nbpsc):
    s = max(nbpsc // 2, 1); k = np.arange(ncbps)
    i = (ncbps // 16) * (k % 16) + k // 16
    return s * (i // s) + (i + ncbps - (16 * i // ncbps)) % s          # coded bit k goes to position j[k]


def conv_half(b):
    """rate-1/2 encoder of 802.11 (133, 171 octal): returns A, B streams."""
    p = np.concatenate([np.zeros(6, np.uint8), b])
    n = len(b); x = [p[6 - d:6 - d + n] for d in range(7)]            # x[d] = input delayed by d
    return x[0] ^ x[2] ^ x[3] ^ x[5] ^ x[6], x[0] ^ x[1] ^ x[2] ^ x[3] ^ x[6]


def tx_symbols(psdu: bytes, mbps: int, first7):
    """Frequency-domain data symbols [nsym, 64] (FFT order) of an 802.11a/g frame, pilots included."""
    nb, cr = RATE[mbps]; ndbps = NDBPS[mbps]; nsym = -(-(16 + 8 * len(psdu) + 6) // ndbps)
    bits = np.zeros(nsym * ndbps, np.uint8)
    bits[16:16 + 8 * len(psdu)] = np.unpackbits(np.frombuffer(psdu, np.uint8)[:, None], axis=1)[:, ::-1].ravel()
    d = bits ^ scr_seq(first7, len(bits)); d[16 + 8 * len(psdu):16 + 8 * len(psdu) + 6] = 0
    A, Bb = conv_half(d)
    if cr == '1/2': c = np.stack([A, Bb], 1).ravel()
    elif cr == '2/3': c = np.stack([A[0::2], Bb[0::2], A[1::2]], 1).ravel()                       # drop B of every 2nd pair
    else: c = np.stack([A[0::3], Bb[0::3], A[1::3], Bb[2::3]], 1).ravel()                          # 3/4: drop B2, A3
    ncbps = 48 * nb; c = c.reshape(nsym, ncbps); il = np.empty_like(c); il[:, _interleave_idx(ncbps, nb)] = c
    g = il.reshape(nsym, 48, nb); lev, norm = _LEV[nb]
    if nb == 1: q = lev[g[:, :, 0]].astype(complex)
    else:
        h = nb // 2; w = 1 << np.arange(h - 1, -1, -1)
        q = (lev[g[:, :, :h] @ w] + 1j * lev[g[:, :, h:] @ w]) / norm
    X = np.zeros((nsym, 64), complex); X[:, DATA_K % 64] = q
    for m in range(nsym): X[m, PILOT_K % 64] = PILOT_V * POLARITY[(m + 1) % 127]
    return X


# L-LTF
_L = np.array([1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1, 1, 1, -1, -1, 1, 1, -1, 1, -1, 1, 1, 1, 1, 0,
               1, -1, -1, 1, 1, -1, 1, -1, 1, -1, -1, -1, -1, -1, 1, 1, -1, -1, 1, -1, 1, -1, 1, 1, 1, 1], float)
KS = np.arange(-26, 27)
LTF64 = np.zeros(64, complex); LTF64[KS % 64] = _L
LTF_T = np.fft.ifft(LTF64)                                  # one 64-sample L-LTF symbol
