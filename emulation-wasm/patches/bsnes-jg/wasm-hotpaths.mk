# Keep link-time optimization bounded to the CPU, its opcode table and the PPU.
# Building all of bsnes (including its auxiliary cores) with LTO is expensive.
$(OBJDIR)/src/cpu.o $(OBJDIR)/src/ppu.o $(OBJDIR)/src/processor/wdc65816.o: override CXXFLAGS += -O3 -flto -msimd128
