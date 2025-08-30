# uptime64.py
from migen import *
from litex.soc.interconnect.csr import AutoCSR, CSR, CSRStatus

class Uptime64(Module, AutoCSR):
    def __init__(self):
        self.latch  = CSR()              # write 1 -> captura atómica
        self.cycles = CSRStatus(64)      # 64-bit -> se mapea como 2x32 si csr_data_width=32

        counter  = Signal(64)
        latched  = Signal(64)

        # Contador libre a clk sys
        self.sync += counter.eq(counter + 1)

        # Latch síncrono (evita 'tearing' en CSR de 64)
        self.sync += If(self.latch.re, latched.eq(counter))

        # Exposición del valor latcheado
        self.comb += self.cycles.status.eq(latched)
