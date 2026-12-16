"""UART transfer and board configuration helpers."""
import base64, glob, gzip, hashlib, os, sys
import zed
HERE = os.path.dirname(os.path.abspath(__file__))
TXPY = os.path.join(HERE, 'tx_iq_capture_rx_local.py')
GPIO = ('for g in $(seq 1011 1023); do [ -d /sys/class/gpio/gpio$g ] || echo $g > /sys/class/gpio/export; done; '
        'for g in 1011 1012 1013 1014; do echo out > /sys/class/gpio/gpio$g/direction; done; '
        'for g in $(seq 1015 1023); do echo in > /sys/class/gpio/gpio$g/direction; done; ')
CNT = ('c=0; for i in $(seq 0 8); do v=$(cat /sys/class/gpio/gpio$((1015+i))/value); c=$((c | (v << i))); done; '
       'echo DETCNT=$c')
STOP = ('pkill -f tx_iq_capture_rx_local.py; echo 0 > /sys/class/gpio/gpio1011/value 2>/dev/null; '
        'for d in /sys/bus/iio/devices/iio:device*; do if [ "$(cat $d/name)" = "cf-ad9361-dds-core-lpc" ]; then '
        'echo 0 > $d/buffer/enable; echo 0 > $d/out_altvoltage0_TX1_I_F1_raw; echo DMA_EN=$(cat $d/buffer/enable); fi; done')


def port():
    if os.environ.get('ZED_UART'):
        return os.environ['ZED_UART']
    c = [p for p in glob.glob('/dev/serial/by-id/*') if 'Cypress' in p]
    if not c:
        sys.exit('no ZedBoard UART on this machine (plug the ZedBoard micro-USB port marked UART into the host)')
    return c[0]


def sh(s, cmd, t=30):
    rc, out = zed.run(s, cmd, t)
    return rc, out.decode('utf-8', 'replace')


def put(s, local, remote):
    raw = open(local, 'rb').read()
    b64 = base64.b64encode(gzip.compress(raw, 9)).decode()
    want = hashlib.md5(raw).hexdigest()
    sh(s, f'rm -f {remote}.b64')
    step = 3000
    for i in range(0, len(b64), step):
        rc, out = sh(s, f"printf %s '{b64[i:i + step]}' >> {remote}.b64")
        if rc:
            sys.exit(f'put failed at {i}: {out}')
    rc, out = sh(s, f'base64 -d {remote}.b64 | gunzip > {remote} && rm {remote}.b64 && md5sum {remote}')
    ok = want in out
    print(f'PUT {remote} {len(raw)} B (sent {len(b64)} chars) md5 ok={ok}')
    if not ok:
        sys.exit(out)


def need(s, local, remote):
    want = hashlib.md5(open(local, 'rb').read()).hexdigest()
    rc, out = sh(s, f'md5sum {remote} 2>/dev/null')
    if want not in out:
        put(s, local, remote)
