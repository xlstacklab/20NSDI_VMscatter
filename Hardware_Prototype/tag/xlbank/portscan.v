// VMscatter experiment with a full-rate real orthogonal design for four antennas.
// Differential shift is implemented by reversing the DDR square wave.
// J2 low for 40 clocks (2 us) on P2-3 pin 79 starts the packet; shorter lows are ignored. 80 clocks per slot.
// Block zero carries the bank index and parity in pilots 13..15 (zero based).
// Pilot 0..3 = all zero, 4..15 = known training signs. Payload uses CRC16.
`timescale 1ns/1ps
module portscan(input wire osc_in,input wire rst_pin,input wire trig_in,
 output wire sw2,output wire sw3,output wire sw4,output wire sw5);
reg [6:0] tick;
reg [2:0] sync;
reg [2:0] blocks;
reg [8:0] lead;
reg [5:0] low;
reg busy;
reg [5:0] slot;
reg [3:0] word,mask;
reg [1:0] bank;
reg [47:0] msg;
wire parity=bank[1]^bank[0];
reg [3:0] hi,lo;
wire a=word[3], b=word[2], c=word[1], d=word[0];
always @* begin
 case({bank,blocks})
  5'd0: msg=48'h584c5374790b; // XLSt
  5'd1: msg=48'h61636b209a2f; // ack 
  5'd2: msg=48'h7c20457802e7; // | Ex
  5'd3: msg=48'h74726120a655; // tra 
  5'd4: msg=48'h4c6172677b4f; // Larg
  5'd5: msg=48'h65205374826e; // e St
  5'd6: msg=48'h61636b209a2f; // ack 
  5'd8: msg=48'h58696e207d85; // Xin 
  5'd9: msg=48'h4c697520735a; // Liu 
  5'd10: msg=48'h7c20576965e6; // | Wi
  5'd11: msg=48'h2d466920b0d5; // -Fi 
  5'd12: msg=48'h6261636b1f95; // back
  5'd13: msg=48'h73636174995a; // scat
  5'd14: msg=48'h746572203686; // ter 
  5'd16: msg=48'h564d73638851; // VMsc
  5'd17: msg=48'h6174746557f0; // atte
  5'd18: msg=48'h72207c20c44d; // r | 
  5'd19: msg=48'h4e534449577d; // NSDI
  5'd20: msg=48'h203230320bcf; //  202
  5'd21: msg=48'h30207c2047b9; // 0 | 
  5'd22: msg=48'h57694669ffc9; // WiFi
  5'd24: msg=48'h34783420fe42; // 4x4 
  5'd25: msg=48'h4d494d4f925d; // MIMO
  5'd26: msg=48'h207c2058c3fc; //  | X
  5'd27: msg=48'h696e204c21a1; // in L
  5'd28: msg=48'h6975207ca460; // iu |
  5'd29: msg=48'h20584c5366d6; //  XLS
  5'd30: msg=48'h7461636b23ab; // tack
  default: msg=0;
 endcase
 case(slot[5:2])
  4'd4: word=msg[47:44];
  4'd5: word=msg[43:40];
  4'd6: word=msg[39:36];
  4'd7: word=msg[35:32];
  4'd8: word=msg[31:28];
  4'd9: word=msg[27:24];
  4'd10: word=msg[23:20];
  4'd11: word=msg[19:16];
  4'd12: word=msg[15:12];
  4'd13: word=msg[11:8];
  4'd14: word=msg[7:4];
  4'd15: word=msg[3:0];
 default: word=0;
 endcase
 // MSB is SM2. Columns map to SM2 through SM5.
 case(slot[1:0])
  0:mask={a,b,c,d};
  1:mask={~b,a,~d,c};
  2:mask={~c,d,a,~b};
  3:mask={~d,~c,b,a};
 endcase
 if(slot<16) begin
  case(slot[3:0])
  4'd0: mask=4'd0;
 4'd1: mask=4'd0;
 4'd2: mask=4'd0;
 4'd3: mask=4'd0;
 4'd4: mask=4'd5;
 4'd5: mask=4'd3;
 4'd6: mask=4'd9;
 4'd7: mask=4'd12;
 4'd8: mask=4'd6;
 4'd9: mask=4'd10;
 4'd10: mask=4'd0;
 4'd11: mask=4'd15;
 4'd12: mask=4'd3;
 4'd13: mask=4'd5 ^ {4{(blocks==0)&&bank[0]}};
 4'd14: mask=4'd6 ^ {4{(blocks==0)&&bank[1]}};
 4'd15: mask=4'd0 ^ {4{(blocks==0)&&parity}};
  endcase
 end
end
always @(posedge osc_in or negedge rst_pin) begin
 if(!rst_pin) begin bank<=0;tick<=0;slot<=0;hi<=0;lo<=0;sync<=7;blocks<=0;lead<=0;busy<=0;low<=0;end
 else begin
  sync<={sync[1:0],trig_in};
  if(sync[2])low<=0; else if(low!=6'd40)low<=low+1'b1;
  if(!busy) begin
   hi<=0;lo<=0;slot<=0;tick<=0;blocks<=0;lead<=0;
   if(!sync[2]&&low==6'd39)busy<=1;
  end else if(lead<9'd310)begin
   // Place the slot boundary in the cyclic prefix. The first four reference slots also use zero phase.
   lead<=lead+1'b1;hi<=0;lo<=15;
  end else begin
   hi<=mask;lo<=~mask;
   if(tick==79)begin
    tick<=0;slot<=slot+1'b1;
    if(slot==63)begin
     blocks<=blocks+1'b1;
     if(blocks==6)begin busy<=0;bank<=bank+1'b1;end
    end
   end else tick<=tick+1'b1;
  end
 end
end
DDR_OUT d2(.Q(sw2),.CLK(osc_in),.CLR(1'b0),.DR(hi[3]),.DF(lo[3]));
DDR_OUT d3(.Q(sw3),.CLK(osc_in),.CLR(1'b0),.DR(hi[2]),.DF(lo[2]));
DDR_OUT d4(.Q(sw4),.CLK(osc_in),.CLR(1'b0),.DR(hi[1]),.DF(lo[1]));
DDR_OUT d5(.Q(sw5),.CLK(osc_in),.CLR(1'b0),.DR(hi[0]),.DF(lo[0]));
endmodule
