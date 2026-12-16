// VMscatter experiment with a full-rate real orthogonal design for four antennas.
// Differential shift is implemented by reversing the DDR square wave.
// J2 low for 40 clocks (2 us) on P2-3 pin 79 starts the packet; shorter lows are ignored. 80 clocks per slot.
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
reg [3:0] hi,lo;
wire a=word[3], b=word[2], c=word[1], d=word[0];
always @* begin
 case(slot[5:2])
  4'd4: word=4'h5;
 4'd5: word=4'h6;
 4'd6: word=4'h4;
 4'd7: word=4'hd;
 4'd8: word=4'h5;
 4'd9: word=4'h3;
 4'd10: word=4'h3;
 4'd11: word=4'h1;
 4'd12: word=4'hf;
 4'd13: word=4'h4;
 4'd14: word=4'h0;
 4'd15: word=4'h0;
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
 4'd13: mask=4'd5;
 4'd14: mask=4'd6;
 4'd15: mask=4'd0;
  endcase
 end
end
always @(posedge osc_in or negedge rst_pin) begin
 if(!rst_pin) begin tick<=0;slot<=0;hi<=0;lo<=0;sync<=7;blocks<=0;lead<=0;busy<=0;low<=0;end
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
     if(blocks==6)busy<=0;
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
