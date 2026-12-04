// UART receiver, 8N1: samples each bit at its centre; one byte out per valid pulse.
module uart_rx #(parameter int CLKS_PER_BIT = 8) (
  input  logic       clk,
  input  logic       rst_n,
  input  logic       rx,
  output logic [7:0] m_data,
  output logic       m_valid
);
  typedef enum logic [1:0] {IDLE, START, DATA, STOP} state_t;
  state_t state;
  logic [7:0] shreg;
  logic [2:0] bitn;
  logic [$clog2(CLKS_PER_BIT+1)-1:0] div;
  logic rx_q, rx_qq;
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      state <= IDLE; shreg <= '0; bitn <= '0; div <= '0; m_valid <= 1'b0; m_data <= '0;
      rx_q <= 1'b1; rx_qq <= 1'b1;
    end else begin
      rx_q <= rx; rx_qq <= rx_q;
      m_valid <= 1'b0;
      case (state)
        IDLE:  if (!rx_qq) begin state <= START; div <= '0; end
        START: if (div == CLKS_PER_BIT/2 - 1) begin
                 div <= '0; state <= rx_qq ? IDLE : DATA; bitn <= '0;
               end else div <= div + 1'b1;
        DATA:  if (div == CLKS_PER_BIT - 1) begin
                 div <= '0; shreg <= {rx_qq, shreg[7:1]};
                 if (bitn == 3'd7) state <= STOP; else bitn <= bitn + 1'b1;
               end else div <= div + 1'b1;
        STOP:  if (div == CLKS_PER_BIT - 1) begin
                 div <= '0; state <= IDLE;
                 if (rx_qq) begin m_data <= shreg; m_valid <= 1'b1; end
               end else div <= div + 1'b1;
      endcase
    end
  end
endmodule
