#!/usr/bin/env python3
"""Orthogonal VMscatter, four receive paths. Rates use accepted tag airtime.
Rho, reference residual and alignment are tested before payload scoring.
Only the diagnostic totals include synchronization and overlap exclusions."""
import argparse, json, multiprocessing, os, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import numpy as np
from scipy.signal import resample_poly

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import ortho_rx as vm_rx

ap = argparse.ArgumentParser()
ap.add_argument("--banks", action="store_true", help="IGLOO xlbank image with pilot-indexed tag payloads")
ap.add_argument("--dump",default="")
ap.add_argument("--port", type=int, default=8086); ap.add_argument("--cap", type=float, default=0.5)
ap.add_argument("--workers", type=int, default=6); ap.add_argument("--bursts", type=int, default=0)
ap.add_argument("--pwr", type=int, default=80, help="source power in quarter dBm"); ap.add_argument("--log", default="")
ap.add_argument("--det-gain", type=int, default=2); ap.add_argument("--det-thr", type=int, default=3)
ap.add_argument("--gains", default="12,10,27,33"); ap.add_argument("--no-server", action="store_true")
ap.add_argument("--tag-mhz", type=float, default=2417.0, help="receive channel: source - 20 MHz (2417) or source + 20 MHz (2457)")
ap.add_argument("--words", action="store_true",help="IGLOO xlwords image, one space-padded word per block")
args = ap.parse_args()
if args.words: args.banks="words"

lock = threading.Lock()
TOT0 = dict(sent=0, trig=0, found=0, lost=0, collided=0, clean=0, blocks=0, blocks_ok=0, bits=0, errs=0, bits_all=0, errs_all=0, bursts=0)
tot = dict(TOT0); views = []; hist = []; variants=[0]*4; tag_counts=[0]*4; status = dict(state="starting", t0=time.time())
BITS = 336
RHO_MIN, EXC_MAX, FIT_MIN = 0.9, 25.0, 10.0


def work(job):
    bseg, xseg, carrier, want, pre, post = job
    xu = resample_poly(xseg, 2, 1, axis=1)
    r = vm_rx.decode_segs([xu[0], xu[1], bseg[0], bseg[1]], carrier=carrier, view=want,banks=args.banks)
    r["pre"] = pre; r["post"] = post
    return r


def process(pool, xr, br, dt, carrier, want_view=True):
    stb, flb = vm_rx.find_packets(br[0]); stx, _ = vm_rx.find_packets(xr[0], step=20)
    if not len(stb): return []
    off = dt * vm_rx.FS                                    # B210 sample a is X300 (interpolated) sample a + off + D
    d = [2 * stx[np.argmin(abs(2 * stx - a - off))] - a - off for a in stb] if len(stx) else []
    d = [v for v in d if abs(v) < 400]
    if d: process.D = float(np.median(d)) if not hasattr(process, "D") else 0.8 * process.D + 0.2 * float(np.median(d))
    D = int(round(off + getattr(process, "D", 0.0)))
    p2 = (br[0].real ** 2 + br[0].imag ** 2)
    jobs = []
    for k, a in enumerate(stb):
        ax = (a + D - 400) // 2
        if a < 4400 or a + 44000 > br.shape[1] or ax < 0 or ax + 21000 > xr.shape[1]: continue
        pre = float(10 * np.log10(p2[a - 4400:a - 400].reshape(-1, 40).mean(1).max() / flb))      # 200 us before the frame
        post = float(10 * np.log10(p2[a + 41400:a + 43800].reshape(-1, 40).mean(1).max() / flb))  # 120 us after it
        jobs.append((br[:, a - 400:a + 41600], xr[:, ax:ax + 21000], carrier, want_view and k % max(1, len(stb) // 6) == 0, pre, post))
    if args.dump and jobs and not getattr(process,"saved",False):
        np.savez(args.dump,b=np.stack([j[0] for j in jobs]),x=np.stack([j[1] for j in jobs]))
        process.saved=True
    res = pool.map(work, jobs) if jobs else []
    if os.environ.get("VM_DEBUG"):
        p = p2[: len(p2) // 40 * 40].reshape(-1, 40).mean(1); on = p > flb * 10 ** .8
        e = np.flatnonzero(np.diff(np.r_[0, on.astype(np.int8), 0])); st, en = e[0::2], e[1::2]
        keep = np.r_[True, st[1:] - en[:-1] > 20]; st = st[keep]; en = en[np.r_[keep[1:], True]]
        rho = {int(a): r.get("rho", 0) for a, r in zip([j_a for j_a in stb if not (j_a < 4400 or j_a + 44000 > br.shape[1])], res)}
        out = []
        for s_, e_ in zip(st, en):
            if e_ - s_ < 75: continue
            lv = 10 * np.log10(p[s_:e_].mean() / flb); r_ = rho.get(int(s_ * 40))
            out.append("%.1f/%d/%.0f%s" % (s_ * 2e-3, (e_ - s_) * 2, lv, "" if r_ is None else "/ours" if r_ >= .5 else "/rho%.2f" % r_))
        print("  ms/us/dB:", " ".join(out), flush=True)
        for a_, r in zip(list(rho), res):
            if r.get("rho", 0) < 0.5:
                q = p[a_ // 40 - 100:a_ // 40 + 1100].reshape(-1, 25).mean(1)
                print("  low rho at %.1f ms, per-antenna SNR %s, power in 50 us steps (dB over floor): %s" % (a_ / 2e4, np.round(r["snr"], 1), " ".join("%.0f" % v for v in 10 * np.log10(q / flb))), flush=True)
    return res


def account(res, sent, trig, logf):
    """returns the carrier offsets of the cleanly decoded frames"""
    car = []; row = []; new = []
    head = [r for r in res if r.get("ok") and r.get("rho", 0) >= RHO_MIN]
    alone = [r for r in head if max(r["excess"]) < EXC_MAX]
    ours = [r for r in alone if r["fit"] >= FIT_MIN]                        # the tag's reference slots were found where the frame puts them
    miss = len(alone) - len(ours)                                           # the tag did not start with this frame: a lost tag packet
    if sent<0 or sent<len(alone):
        print("Unreliable ESP counter, batch omitted",sent,len(alone)); return []
    with lock:
        tot["bursts"] += 1; tot["sent"] += sent; tot["trig"] += trig
        tot["lost"] += miss; tot["collided"] += sent - len(alone)
        tot["bits_all"] += BITS * len(head); tot["errs_all"] += sum(r["errors"] for r in head)
        for r in ours:
            variants[r["variant"]]+=1
            if args.banks: tag_counts[r["tag_bank"]]+=1
            tot["found"] += 1; tot["bits"] += BITS; tot["blocks"] += 7
            e = r.get("errors", BITS // 2); nc = sum(r.get("crc", []))
            tot["errs"] += e; tot["blocks_ok"] += nc; tot["clean"] += nc == 7
            row.append(0 if nc == 7 else 3)
            car.append(r["carrier"])
            if "view" in r:
                v = r.pop("view"); v.update(raw=r["raw"], crc=r["crc"], snr=[round(q, 1) for q in r["snr"]], sinr=round(r["sinr"], 1),
                                            carrier=round(r["carrier"]), s0=r["s0"], errors=e, t=time.time())
                new.append(v)
        if new: views[:] = new
        row += [1] * miss + [2] * (sent - len(alone))             # 0 clean, 3 bit errors, 1 lost, 2 left out
        hist.extend(row); del hist[:-200]
    if logf:
        for r in res:
            r.pop("view", None); logf.write(json.dumps(r) + "\n")
        logf.flush()
    return car


def state():
    with lock:
        t = dict(tot); v = list(views); h = list(hist); s = dict(status)
        t["ber"] = t["errs"] / t["bits"] if t["bits"] else None
        t["prr"] = t["clean"]/t["found"] if t["found"] else None
        # Measured CRC-verified STC bits including parity, per accepted tag airtime.
        t["air_s"]=t["blocks"]*vm_rx.NSLOT*vm_rx.SLOT/vm_rx.FS
        t["kbps"]=t["blocks_ok"]*48/t["air_s"]/1000 if t["air_s"] else None
        t["payload_kbps"]=t["blocks_ok"]*32/t["air_s"]/1000 if t["air_s"] else None
        t["variants"]=variants.copy()
        t["tag_counts"]=tag_counts.copy()
    return dict(ver=os.path.getmtime(os.path.join(HERE, 'words.html' if args.words else 'ortho.html')), tot=t, views=v, batch=t['bursts'], hist=h, status=s, now=time.time())


class Hd(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_GET(self):
        peer=os.environ.get("SSH_CONNECTION","").split()
        if self.client_address[0] not in (["127.0.0.1"]+peer[:1]):
            self.send_error(403);return
        if self.path.startswith("/state"): b = json.dumps(state(),allow_nan=False).encode(); ct = "application/json"
        else:
            b = open(os.path.join(HERE, "words.html" if args.words else "ortho.html"), "rb").read(); ct = "text/html; charset=utf-8"
        self.send_response(200); self.send_header("Content-Type", ct); self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)


def main():
    pool = multiprocessing.get_context("fork").Pool(args.workers)        # before any thread and before the radios
    if not args.no_server:
        srv = ThreadingHTTPServer(("0.0.0.0", args.port), Hd); threading.Thread(target=srv.serve_forever, daemon=True).start()
    import vm_rig
    rig = vm_rig.Rig(esp_pwr_q=args.pwr, det_gain=args.det_gain, det_thr=args.det_thr, hold=86400,
                     gains=tuple(int(g) for g in args.gains.split(",")))
    rig.ser.reset_input_buffer()
    rig.ser.write(b'VARY\nST\n');time.sleep(.3)
    rsp=rig.ser.read(rig.ser.in_waiting).decode(errors="replace")
    print("EXCITATION",rsp)
    assert "VARY,4" in rsp and "running=0" in rsp and "int_us=20000" in rsp
    rig.tune(args.tag_mhz * 1e6, rig.gains)
    logf = open(args.log, "a") if args.log else None
    carrier = None; k = 0
    rig.capture(0.3)                                       # warm-up: the first frames after start-up are not measured
    c_prev = rig.triggers(); trig_box = [c_prev]
    status["state"] = "running"
    try:
        while (not args.bursts or k < args.bursts) and time.time()-status["t0"] < 86200:
            t0 = time.time()
            try: xr, br, sent, dt = rig.capture(args.cap)
            except RuntimeError as e:
                print("capture failed:", e, flush=True); time.sleep(.5); c_prev = rig.triggers(); continue
            t1 = time.time()
            th = threading.Thread(target=lambda: trig_box.__setitem__(0, rig.triggers())); th.start()   # read the counter while decoding
            res = process(pool, xr, br, dt, carrier)
            th.join(); trig = (trig_box[0] - c_prev) % 512; c_prev = trig_box[0]
            car = account(res, sent, trig, logf)
            if k==239 and logf and not args.bursts:
                logf.close(); logf=None
            if car: carrier = float(np.median(car)) if carrier is None else 0.7 * carrier + 0.3 * float(np.median(car))
            k += 1
            with lock: t = dict(tot)
            print("burst %4d sent %2d triggered %2d counted %2d | sent %6d lost %4d left out %5d counted %6d clean %6d | bits %8d errors %5d BER %.2e | %.0f+%.0f ms" % (
                k, sent, trig, t["found"] - getattr(main, "f0", 0), t["sent"], t["lost"], t["collided"], t["found"], t["clean"], t["bits"], t["errs"],
                t["errs"] / max(t["bits"], 1), 1e3 * (t1 - t0), 1e3 * (time.time() - t1)), flush=True)
            main.f0 = t["found"]
    except KeyboardInterrupt:
        pass
    finally:
        status["state"] = "stopped"; pool.terminate()
        print("TOTALS", json.dumps(state()["tot"]))
        if logf: logf.close()


if __name__ == "__main__":
    main()
