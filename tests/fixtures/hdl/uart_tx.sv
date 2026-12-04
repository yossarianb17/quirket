// UART transmitter, 8N1, LSB first. Bytes come in on a valid/ready stream.
module uart_tx #(parameter int CLKS_PER_BIT = 8) (
  input  logic       clk,
  input  logic       rst_n,
  input  logic [7:0] s_data,
  input  logic       s_valid,
  output logic       s_ready,
  output logic       tx
);
  logic [9:0] shreg;
  logic [3:0] nbits;
  logic [$clog2(CLKS_PER_BIT+1)-1:0] div;
  assign s_ready = (nbits == 0);
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      shreg <= '1; nbits <= '0; div <= '0; tx <= 1'b1;
    end else if (nbits == 0) begin
      tx <= 1'b1;
      if (s_valid) begin
        shreg <= {1'b1, s_data, 1'b0}; nbits <= 4'd10; div <= '0;
      end
    end else begin
      tx <= shreg[0];
      if (div == CLKS_PER_BIT - 1) begin
        div <= '0; shreg <= {1'b1, shreg[9:1]}; nbits <= nbits - 1'b1;
      end else div <= div + 1'b1;
    end
  end
endmodule
