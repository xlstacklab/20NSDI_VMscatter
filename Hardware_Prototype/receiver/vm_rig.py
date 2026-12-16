#!/usr/bin/env python3
"""VMscatter bench: ESP32 (Wi-Fi source), ZedBoard (packet detector -> trigger), IGLOO tag, X300 + B210 (4 receive antennas).

All four receive channels are tuned to the tag's channel (source channel - 20 MHz). The B210 samples at 20 MS/s; the
X300 is on a 1 Gb/s link, so its two channels sample at 10 MS/s (the receiver interpolates them). Nothing listens to the
source channel: the receiver knows the excitation because the source sends a known Wi-Fi frame (see vm_rx.py).
The helpers in ../trigger (ESP32 serial set-up, ZedBoard detector start) are used unchanged.
"""
import os, re, sys, time, threading
import numpy as np, uhd

HERE = os.path.dirname(os.path.abspath(__file__))
T4 = os.path.join(HERE, "..", "trigger")
FS = 20e6
F_SRC = 2437e6                 # Wi-Fi channel 6
F_TAG = F_SRC - 20e6           # the tag's 20 MHz square wave moves the frame here
NAMES = ["X300 A", "X300 B", "B210 A", "B210 B"]
ANT = ["TX/RX", "TX/RX", "RX2", "TX/RX"]


class Rig:
    def __init__(self, esp_pwr_q=80, det_gain=0, det_thr=3, hold=600, gains=(12, 10, 27, 33), tag=True):
        cwd = os.getcwd(); os.chdir(T4); sys.path.insert(0, T4)
        import paths16b, zed16d
        self.x = uhd.usrp.MultiUSRP("type=x300,addr=192.168.10.2")
        self.x.set_clock_source("internal"); self.x.set_time_source("internal")
        self.x.set_clock_source_out(True); self.x.set_time_source_out(True)
        self.x.set_rx_subdev_spec(uhd.usrp.SubdevSpec("A:0 B:0"))
        self.b = uhd.usrp.MultiUSRP("type=b200,serial=3167758,master_clock_rate=20e6,num_recv_frames=512")
        self.b.set_rx_subdev_spec(uhd.usrp.SubdevSpec("A:A A:B"))
        self.b.set_clock_source("external"); self.b.set_time_source("external")
        for u, fs in ((self.x, FS / 2), (self.b, FS)):
            u.set_rx_rate(fs)
            assert abs(u.get_rx_rate(0) - fs) < 1
        self.tune(F_TAG, gains)
        time.sleep(1.0)
        assert self.b.get_mboard_sensor("ref_locked").to_bool(), "B210 is not locked to the X300's 10 MHz"
        # one time base for both radios (shared PPS), so that a frame sits at the same place in both recordings
        t = self.x.get_time_last_pps().get_real_secs(); t0 = time.time()
        while self.x.get_time_last_pps().get_real_secs() == t and time.time() - t0 < 2.5: time.sleep(.01)
        z = uhd.types.TimeSpec(0.0); self.x.set_time_next_pps(z); self.b.set_time_next_pps(z); time.sleep(1.2)
        assert self.x.get_time_last_pps().get_real_secs() == self.b.get_time_last_pps().get_real_secs(), "PPS"
        self.ser = paths16b.init_esp()
        self.ser.reset_input_buffer(); self.ser.write(b"PWR %d\n" % esp_pwr_q); time.sleep(.3)
        self.ser.read(self.ser.in_waiting)
        self.zed16 = zed16d
        self.z = zed16d.enable(det_gain, det_thr, hold) if tag else None
        os.chdir(cwd)
        self.streams = []
        for u in (self.x, self.b):
            st = uhd.usrp.StreamArgs("fc32", "sc16"); st.channels = [0, 1]
            self.streams.append(u.get_rx_stream(st))

    def tune(self, fc, gains):
        for j, u in enumerate((self.x, self.b)):
            for c in (0, 1):
                u.set_rx_freq(uhd.types.TuneRequest(fc), c); u.set_rx_antenna(ANT[2 * j + c], c)
                if u is self.b: u.set_rx_bandwidth(FS, c)
                u.set_rx_gain(gains[2 * j + c], c)
        self.gains = list(gains); time.sleep(.2)

    def triggers(self):
        return self.zed16.count(self.z) if self.z else 0

    def _grab(self, k, n, t0, out, err, ser):
        rx = self.streams[k]; buf = out[k]; n = buf.shape[1]
        tmp = np.empty((2, rx.get_max_num_samps() * 64), np.complex64); md = uhd.types.RXMetadata()
        c = uhd.types.StreamCMD(uhd.types.StreamMode.num_done); c.num_samps = n; c.stream_now = False
        c.time_spec = uhd.types.TimeSpec(t0)
        rx.issue_stream_cmd(c)
        got = 0; ran = stopped = False
        while got < n:
            r = rx.recv(tmp, md, 2.0)
            if md.error_code != uhd.types.RXMetadataErrorCode.none or r == 0:
                err[k] = str(md.error_code); break
            if got == 0: self.t_first[k] = md.time_spec.get_real_secs()
            m = min(r, n - got); buf[:, got:got + m] = tmp[:, :m]; got += m
            if ser and not ran and got >= 0.02 * FS: ser.write(b"RUN\n"); ran = True
            if ser and not stopped and got >= n - 0.07 * FS: ser.write(b"STOP\n"); stopped = True
        if got < n and not err[k]: err[k] = "short"
        if ser and not stopped: ser.write(b"STOP\n")

    def capture(self, seconds=0.5):
        """One recording during which the source sends frames. Returns (X300 [2, n/2] at 10 MS/s, B210 [2, n] at 20 MS/s,
        number of frames the source sent, B210 start time - X300 start time in seconds)."""
        n = int(FS * seconds) // 2 * 2
        out = [np.zeros((2, n // 2), np.complex64), np.zeros((2, n), np.complex64)]; err = ["", ""]
        self.ser.reset_input_buffer(); self.t_first = [0.0, 0.0]
        t0 = self.x.get_time_now().get_real_secs() + 0.12
        th = [threading.Thread(target=self._grab, args=(k, n, t0, out, err, self.ser if k == 1 else None)) for k in (0, 1)]
        for t in th: t.start()
        for t in th: t.join()
        time.sleep(.08)
        raw = self.ser.read(self.ser.in_waiting).decode(errors="replace")
        if err[0] or err[1]: raise RuntimeError("capture: %s" % err)
        m = re.findall(r"D,(\d+),(\d+),(\d+),(\d+)", raw)
        return out[0], out[1], (int(m[-1][2]) if m else -1), self.t_first[1] - self.t_first[0]


if __name__ == "__main__":
    r = Rig()
    for i in range(3):
        c0 = r.triggers(); xr, br, sent, dt = r.capture(0.5); c1 = r.triggers()
        print("sent", sent, "triggers", (c1 - c0) % 512, "peak", abs(xr).max(1).round(3), abs(br).max(1).round(3))
