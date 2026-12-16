#!/usr/bin/env python3
"""IGLOO time-division test. Matched copy of Wi-Fi across two synchronized USRPs."""
from pathlib import Path
import numpy as np, uhd, math, json, threading
import glob, serial, re, time, signal, sys, atexit
def quit_handler(*_):sys.exit(1)
for sig in (signal.SIGHUP,signal.SIGTERM):signal.signal(sig,quit_handler)
def init_esp():
    p=glob.glob('/dev/serial/by-id/*Espressif*7C:4F:AD:BC:4C:98*')[0]
    ser=serial.Serial(baudrate=115200,timeout=.1,write_timeout=1,exclusive=True)
    ser.port=p;ser.dtr=ser.rts=False;ser.open()
    def close():
        if ser.is_open:
            ser.write(b'STOP\n');time.sleep(.2);ser.write(b'ST\n');time.sleep(.25)
            print('STOPPED',ser.read(ser.in_waiting).decode(errors='replace').strip().splitlines()[-3:])
            ser.close()
    atexit.register(close)
    time.sleep(2.6)
    for c in ('STOP','RATE G6','TYPE P','LEN 1496','CH 6','PWR 40','INT 20000','ST'):
        ser.reset_input_buffer(); ser.write(c.encode()+b'\n');time.sleep(1.5 if c.startswith('RATE') else .2)
    status=ser.read(ser.in_waiting).decode(errors='replace').strip()
    print('ESP',status)
    assert all(t in status for t in ('ch=6,','rate=G6,','mpdu=1496,','int_us=20000,','pwr_q=40,','running=0','type=P'))
    return ser

sys.path.insert(0,str(Path(__file__).resolve().parents[3]/'21NSDI_TScatter/Hardware_Prototype/receiver'))   # TScatter repository, cloned next to this one

from concurrent.futures import ThreadPoolExecutor
FS=10_000_000
FC=2440e6
def db(v):return 10*np.log10(v+1e-20)
def watts(v):return v.real*v.real+v.imag*v.imag

def pps_edge(u, wait=2.5):
    """wait for the next PPS edge seen by this device; False if none comes"""
    t = u.get_time_last_pps().get_real_secs(); t0 = time.time()
    while time.time() - t0 < wait:
        time.sleep(0.01)
        if u.get_time_last_pps().get_real_secs() != t: return True
    return False


def set_time():
    okb = pps_edge(b)                                  # the B210 only sees an edge if the PPS cable works
    okx = pps_edge(x)                                  # right after an X300 edge: almost 1 s before the next
    z = uhd.types.TimeSpec(0.0); x.set_time_next_pps(z); b.set_time_next_pps(z)
    time.sleep(1.2)
    tx, tb = x.get_time_last_pps().get_real_secs(), b.get_time_last_pps().get_real_secs()
    return okx, okb, tx, tb



def grab(rx,buf,ser):
    n=buf.shape[1]
    tmp=np.empty((len(buf),rx.get_max_num_samps()*32),np.complex64)
    md=uhd.types.RXMetadata()
    k=0;ran=stopped=False
    while k<n:
        r=rx.recv(tmp,md,2.0)
        if md.error_code!=uhd.types.RXMetadataErrorCode.none or r==0:
            raise RuntimeError(f'RX {k} {md.error_code}')
        t=md.time_spec.get_real_secs()
        if k==0:t0=t
        if abs((t-t0)*FS-k)>.55:
            if ser:ser.write(b'STOP\n')
            raise RuntimeError(f'RX discontinuity {k} {t0} {t-t0} {r}')
        count=min(r,n-k)
        buf[:,k:k+count]=tmp[:,:count]
        k+=count
        if ser and not ran and k>=FS//10:
            ser.write(b'RUN\n');ran=True
        if ser and not stopped and k>=n-FS*19//100:
            ser.write(b'STOP\n');stopped=True
    return t0

def capture(ser,cycle,packets):
    n=FS*(packets*2+30)//100
    data=np.empty((4,n),np.complex64);data.fill(0)
    rxs=[]
    for u,chans in ((x,[0,1]),(b,[0,1])):
        st=uhd.usrp.StreamArgs('fc32','sc16');st.channels=chans
        rxs.append(u.get_rx_stream(st))
    time.sleep(.15)
    ser.reset_input_buffer()
    start=math.ceil(x.get_time_now().get_real_secs()+.4)+.04+.013*(cycle%10)
    for rx in rxs:
        c=uhd.types.StreamCMD(uhd.types.StreamMode.num_done)
        c.num_samps=n+20000
        c.stream_now=False;c.time_spec=uhd.types.TimeSpec(start)
        rx.issue_stream_cmd(c)
    try:
        with ThreadPoolExecutor(2) as pool:
            a=pool.submit(grab,rxs[0],data[:2],None)
            d=pool.submit(grab,rxs[1],data[2:],ser)
            t1=a.result();t2=d.result()
        time.sleep(.1)
        raw=ser.read(ser.in_waiting).decode(errors='replace')
        print('COUNTERS',raw.strip().splitlines(),'samples',n,'start',start,t1,t2)
        assert abs(t1-start)<.001 and abs(t2-start)<.001
        [(q,f,done,miss)]=re.findall(r'D,(\d+),(\d+),(\d+),(\d+)',raw)
        assert q==done and f==miss=='0' and 'R,int_us=20000,mpdu=1496,ch=6,rate=G6' in raw
        return data,int(done),t1,t2
    finally:
        ser.write(b'STOP\n')
        time.sleep(.12)


from scipy.fft import fft,ifft
tones=np.array([0.,10000.,15625.,25000.,40000.])
names=['XA','XB','BA','BB']
indices=np.arange(-240,241)
phases=np.exp(-2j*np.pi*np.outer(np.r_[tones,-tones[1:]],np.arange(18400))/FS).astype('complex64')
def metrics(z,q,lag):
    # A frequency-shifted correlator over all integer lags in +/-24 us.
    n=len(z); L=20000
    v=fft(q[12:12+n],L)
    c=fft(z,L).conj()
    a=watts(ifft(fft(phases*q[None,12:12+n],L)*c)[:,indices])/(np.sum(watts(z))*n)
    # Avoid repeat alignment at the OFDM cyclic prefix in the floor estimate.
    out=[]
    for h in range(5):
        plus=a[h];minus=a[4+h if h else 0]
        pair=.5*(plus+minus)
        i=np.argmax(pair)
        floor=.5*(np.median(plus)+np.median(minus))
        out.append([float(db(vv)) for vv in (plus[i],minus[i],pair[i],floor)]+[int(lag+indices[i]),int(indices[i])])
    return np.round(out,2).tolist()
def analyze(data,nd,t1,t2,ref,tag,cycle):
    power=watts(data).reshape(4,-1,200).mean(axis=2)
    floor=np.percentile(power,20,axis=1)
    peak=[round(float(db(watts(x).max())),2) for x in data]
    clips=[int(np.count_nonzero((abs(x.real)>.9999)|(abs(x.imag)>.9999))) for x in data]
    # Find the recurring 2.024-ms frames independently of tag strength.
    best=[]
    for src in (ref,ref+1):
        for thresh in (20,14,10):
            above=power[src]>floor[src]*10**(thresh/10)
            edges=np.flatnonzero(np.diff(np.r_[0,above.astype(int),0])).reshape(-1,2)
            starts={}
            for i,j in edges:
                if not 96<=j-i<=107:continue
                us=i*20-100000
                slot=round(us/20000)
                if not 1<=slot<=nd or abs(us-slot*20000)>8000:continue
                if slot not in starts or abs(us-slot*20000)<abs(starts[slot]*20-100000-slot*20000):
                    starts[slot]=int(i)
            if len(starts)>len(best):best=starts;rr=src
    print('BURST',cycle,tag,'direct',names[ref:ref+2],'tx',nd,'windows',len(best),'floor',db(floor).round(1),'peaks',peak,'clips',clips)
    if not best:return
    rt=t1 if ref==0 else t2
    ct=t2 if ref==0 else t1
    lag=round((rt-ct)*FS)+(65 if ref==0 else -65)
    for slot,i in best.items():
        pos=i*200+800
        end=pos+18400
        rec={'group':tag,'burst':cycle,'slot':slot,'time':rt+(pos+end)/2/FS,'ref':names[rr],
             'dbfs':[round(float(db(watts(v[pos:end]).mean())),2) for v in data],'paths':{}}
        for src in (ref,ref+1):
            for dst in (2-ref,3-ref):
                z=data[src,pos:end]
                q=data[dst,pos+lag-12:end+lag+12]
                rec['paths'][names[src]+'-'+names[dst]]=metrics(z,q,lag)
        print('ROW',json.dumps(rec,separators=(',',':')))
def setup(ref,side):
    for j,u in enumerate((x,b)):
        fc=FC if ref==2*j else FC+side*20e6
        for c in (0,1):
            g=([3,0,21,39] if ref==2*j else [12,10,27,33])[j*2+c]
            u.set_rx_gain(0,c);u.set_rx_freq(uhd.types.TuneRequest(fc),c)
            u.set_rx_antenna(['TX/RX','TX/RX','RX2','TX/RX'][2*j+c],c)
            if u is b:u.set_rx_bandwidth(FS,c)
            u.set_rx_gain(g,c)
        time.sleep(.15)
        print('CONFIG',[(names[2*j+c],u.get_rx_antenna(c),u.get_rx_freq(c),u.get_rx_gain(c)) for c in (0,1)])
if __name__=='__main__':
    x=uhd.usrp.MultiUSRP('type=x300,addr=192.168.10.2')
    x.set_clock_source('internal');x.set_time_source('internal')
    x.set_clock_source_out(True);x.set_time_source_out(True)
    x.set_rx_subdev_spec(uhd.usrp.SubdevSpec('A:0 B:0'))
    b=uhd.usrp.MultiUSRP('type=b200,serial=3167758,master_clock_rate=20e6,num_recv_frames=512')
    b.set_rx_subdev_spec(uhd.usrp.SubdevSpec('A:A A:B'))
    b.set_clock_source('external');b.set_time_source('external')
    for u,gain in ((x,5),(b,22)):
        u.set_rx_rate(FS)
        for c in (0,1):
            u.set_rx_freq(uhd.types.TuneRequest(FC),c)
            u.set_rx_gain(gain,c);u.set_rx_antenna('TX/RX',c)
            if u is b:u.set_rx_bandwidth(FS,c)
            assert abs(u.get_rx_rate(c)-FS)<1
    time.sleep(1)
    okx,okb,tx,tb=set_time()
    print('PPS',okx,okb,tx,tb,'locked',b.get_mboard_sensor('ref_locked').to_bool())
    assert okx and okb and tx==tb and b.get_mboard_sensor('ref_locked').to_bool()
    ser=init_esp()
    reps=int(sys.argv[1]) if len(sys.argv)>1 else 3
    rows=[]
    for ref in (0,2):
        for side in (-1,1):
            setup(ref,side)
            for j in range(reps):
                analyze(*capture(ser,j,25),ref,('L' if side<0 else 'U')+('B' if ref==0 else 'X'),j)

