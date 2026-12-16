#!/usr/bin/env python3
"""ZedBoard J2, RX A only. Existing LSC image selects bs_edet.
The cyclic words carry GPIO data in the low bits, not an RF test waveform."""
import sys,os,time,glob,re,atexit,signal
import numpy as np
# zed.py, zed_tag.py and tx_iq_capture_rx_local.py come from the LScatter repository (clone it next to this one, or set LSCATTER_ZED).
HERE=os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0,os.path.abspath(os.environ.get('LSCATTER_ZED',os.path.join(HERE,'..','..','..','20SIGCOMM_LScatter','zed'))))
import zed_tag as zt
import zed
def command(board,s,t=20):
    rc,o=zt.sh(board,s,t)
    if rc:raise RuntimeError(o)
    return o.strip()
def enable(g=14,k=3,hold=120):
    assert 0<=g<=40 and 0<=k<8
    s=zed.open_port(zt.port())
    def stop():
        if not s.is_open:return
        try:
            print('ZSTOP',command(s,'echo 0 >/sys/class/gpio/gpio1011/value; if [ -s /tmp/vm16.pid ]; then p=$(cat /tmp/vm16.pid); if [ -e /proc/$p/cmdline ] && grep -aq vm16_pulse /proc/$p/cmdline; then kill $p; fi; fi; sleep .25; echo 0 >/sys/bus/iio/devices/iio:device3/buffer/enable; cat /sys/class/gpio/gpio1011/value /sys/bus/iio/devices/iio:device3/buffer/enable'))
        finally:s.close()
    assert command(s,'md5sum /boot/BOOT.BIN').startswith('81dd82789')
    assert command(s,'cat /sys/bus/iio/devices/iio:device3/buffer/enable')=='0'
    # 10 us low edge, then idle high. Control window spans the Wi-Fi frame.
    a=np.zeros((62720,2),'<i2');a[307:,0]=15;a[:154,1]=1
    a.tofile('vm16_pulse.bin')
    zt.need(s,zt.TXPY,'/tmp/vm16_driver.py')
    zt.need(s,'vm16_pulse.bin','/tmp/vm16_pulse.bin')
    zt.need(s,os.path.join(HERE,'gpio_fast.py'),'/tmp/gpio_fast.py')
    atexit.register(stop)
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(1))
    signal.signal(signal.SIGHUP,lambda *_:sys.exit(1))
    cfg=zt.GPIO+'for i in 1016 1017 1018 1019; do echo out >/sys/class/gpio/gpio$i/direction; echo 0 >/sys/class/gpio/gpio$i/value; done; '
    cfg+=' '.join(f'echo {(k>>i)&1} >/sys/class/gpio/gpio{1012+i}/value;' for i in range(3))
    cfg+=f' nohup python3 /tmp/vm16_driver.py --raw --iq /tmp/vm16_pulse.bin --out /tmp/vm16.fc32 --center-freq 2470000000 --rx-lo-offset-hz -33000000 --sample-rate 30720000 --tx-rf-bandwidth 5000000 --rx-rf-bandwidth 20000000 --tx-gain -89 --rx-gain {g} --tx-port A --rx-port A_BALANCED --rx-buffer-size 65536 --chunks 1 --tx-hold-s {hold} >/tmp/vm16.log 2>&1 & echo $! >/tmp/vm16.pid; '
    cfg+='for i in $(seq 1 80); do grep -q TX_HOLD /tmp/vm16.log && break; sleep .25; done; tail -5 /tmp/vm16.log; grep -q TX_HOLD /tmp/vm16.log && echo 1 >/sys/class/gpio/gpio1011/value'
    print('ZSTART',command(s,cfg,35))
    print('ZREAD',command(s,'cd /sys/bus/iio/devices/iio:device1; cat in_voltage0_rf_port_select out_altvoltage0_RX_LO_frequency in_voltage0_hardwaregain out_voltage0_hardwaregain'))
    print('EDBG',command(s,'python3 /tmp/gpio_fast.py; cat /sys/bus/iio/devices/iio:device4/buffer/enable'))
    return s
def count(s):
    v=command(s,"python3 -c 'import mmap,os,struct; f=os.open(\"/dev/mem\",os.O_RDONLY|os.O_SYNC); m=mmap.mmap(f,4096,mmap.MAP_SHARED,mmap.PROT_READ,offset=0xE000A000); print((struct.unpack(\"<I\",m[0x6C:0x70])[0]>>23)&511)'")
    return int(v.splitlines()[-1])
if __name__=='__main__':
    from paths16b import init_esp
    ser=init_esp()
    s=enable(int(sys.argv[1]),int(sys.argv[2]),45)
    for state in [0,1,0,1,0]:
        c=count(s);ser.reset_input_buffer()
        if state:ser.write(b'RUN\n')
        time.sleep(1.01);ser.write(b'STOP\n');time.sleep(.15)
        d=count(s)
        print('DETECT',state,(d-c)%512,ser.read(ser.in_waiting).decode(errors='replace').strip().splitlines()[-2:])

