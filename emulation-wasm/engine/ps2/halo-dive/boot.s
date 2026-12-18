.set noreorder
.section .text.boot, "ax"
.globl _start
_start:
    lui $sp, 0x01ff
    jal flight
    nop
1:
    b 1b
    nop

.text
.globl getCommandBuffer
getCommandBuffer:
    li $a0, 2
    li $v1, 0x7a
    syscall
    jr $ra
    nop

.globl sendDma
sendDma:
    li $v1, 0x77
    syscall
    jr $ra
    nop
