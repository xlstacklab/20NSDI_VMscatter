"""Presets stored as 28 CRC-protected ROM words. Synthesize the generated RTL."""
from pathlib import Path
from binascii import crc_hqx
SETS = (("Xin", "Liu", "XL", "STAK", "MIMO", "WiFi", "4x4"),
        ("VM", "TAG", "OFDM", "SYNC", "CODE", "BITS", "DATA"),
        ("XTRA", "LRGE", "STAK", "LAB", "NSDI", "2020", "VM"),
        ("LINK", "RF", "WAVE", "TONE", "PATH", "GAIN", "PHAS"))
assert len(SETS)==4 and all(len(row)==7 for row in SETS)
assert all(0<len(w)<=4 and w.isalnum() for row in SETS for w in row)
ROWS=[[word.ljust(4).encode("ascii") for word in row] for row in SETS]
def encoded(w):
    assert len(w)==4
    return w+crc_hqx(w,65535).to_bytes(2,'big')
if __name__=="__main__":
    p=Path(__file__).resolve().parent
    s=(p.parent/"orthocp"/"portscan.v").read_text()
    s=s.replace('reg [3:0] word,mask;', '''reg [3:0] word,mask;
reg [1:0] bank;
reg [47:0] msg;
wire parity=bank[1]^bank[0];''')
    lut=" case({bank,blocks})\n"+''.join(
        f"  5'd{8*i+j}: msg=48'h{encoded(w).hex()}; // {w.decode()}\n"
        for i,row in enumerate(ROWS) for j,w in enumerate(row))
    lut+="  default: msg=0;\n endcase\n case(slot[5:2])\n"+''.join(
        f"  4'd{i+4}: word=msg[{47-4*i}:{44-4*i}];\n" for i in range(12))
    s=s[:s.index(' case(slot[5:2])')]+lut+s[s.index(' default: word'):]
    s=s.replace("4'd13: mask=4'd5;", "4'd13: mask=4'd5 ^ {4{(blocks==0)&&bank[0]}};")
    s=s.replace("4'd14: mask=4'd6;", "4'd14: mask=4'd6 ^ {4{(blocks==0)&&bank[1]}};")
    s=s.replace("4'd15: mask=4'd0;", "4'd15: mask=4'd0 ^ {4{(blocks==0)&&parity}};")
    s=s.replace("if(!rst_pin) begin tick","if(!rst_pin) begin bank<=0;tick")
    s=s.replace("if(blocks==6)busy<=0;", "if(blocks==6)begin busy<=0;bank<=bank+1'b1;end")
    s=s.replace("// Pilot", "// Block zero carries the bank index and parity in pilots 13..15 (zero based).\n// Pilot")
    (p/"portscan.v").write_text(s)
