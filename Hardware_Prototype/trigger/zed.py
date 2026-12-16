"""Execute commands on the dedicated ZedBoard UART at 115200 baud."""
import re, time, serial
PROMPT_RE = re.compile(rb"[#$] $")


def open_port(port):
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.2
    s.dtr = False
    s.rts = False
    s.exclusive = True
    s.open()
    return s


def run(s, cmd, timeout=30.0):
    """Run cmd on the board; return (exit_code, output_bytes). Output is taken between markers."""
    s.reset_input_buffer()
    line = "printf '%%s_%%s\\n' __ZEDBEG X; { %s ; }; printf '%%s_%%s\\n' __ZEDEND $?" % cmd
    s.write(line.encode() + b"\r")
    # The UART has no flow control: drain the port in a tight loop and only scan the tail,
    # otherwise the 4 KB tty buffer overflows and bytes are silently dropped.
    buf, end = bytearray(), time.time() + timeout
    endpat = re.compile(rb"__ZEDEND_\d+\r?\n")
    while time.time() < end:
        chunk = s.read(s.in_waiting or 1)
        if chunk:
            buf += chunk
            if endpat.search(buf, max(0, len(buf) - len(chunk) - 64)):
                break
    buf = bytes(buf)
    m = re.search(rb"__ZEDBEG_X\r?\n(.*)__ZEDEND_(\d+)\r?\n", buf, re.S)
    if not m:
        raise TimeoutError("no end marker within %.0fs; got %d bytes" % (timeout, len(buf)))
    # wait briefly for the prompt so the next command starts clean
    t2 = time.time() + 2
    while time.time() < t2 and not PROMPT_RE.search(buf[-8:]):
        buf += s.read(4096)
    return int(m.group(2)), m.group(1).replace(b"\r\n", b"\n")
