ENTRY(_start)
SECTIONS
{
  . = 0x100000;
  .flight : ALIGN(16) {
    *(.text.boot)
    *(.text*)
    *(.rodata*)
    *(.data*)
    *(.sdata*)
    *(.bss*)
    *(COMMON)
  }
  /DISCARD/ : { *(.reginfo) *(.MIPS.abiflags) *(.comment) *(.pdr) *(.note*) *(.eh_frame*) }
}
