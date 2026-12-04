module counter #(parameter W = 4) (input logic clk, input logic rst_n, input logic en,
  output logic [W-1:0] count, output logic wrap);
  logic [W-1:0] q;
  always_ff @(posedge clk or negedge rst_n)
    if (!rst_n) q <= '0; else if (en) q <= q + 1'b1;
  assign count = q;
  assign wrap = en && (q == {W{1'b1}});
endmodule
