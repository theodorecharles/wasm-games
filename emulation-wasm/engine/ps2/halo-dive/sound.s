.set noreorder
.text
# Nonresident IOP module. Each note contains a little ADPCM sample.
# Get a position-independent pointer to the sample by branching over it.
move $t9, $ra
bal sound
nop
.incbin "note.adpcm"
sound:
    move $a0, $ra
    lui $t0, 0x1f90
    li $t1, 0xc010
    sh $t1, 0x19a($t0)
    li $t1, 0x4000
    sh $zero, 0x1a8($t0)
    sh $t1, 0x1aa($t0)
    sh $zero, 0x1c0($t0)
    sh $t1, 0x1c2($t0)
    li $t2, NOTE_WORDS
1:
    lhu $t3, 0($a0)
    addiu $t2, $t2, -1
    sh $t3, 0x1ac($t0)
    bne $t2, $zero, 1b
    addiu $a0, $a0, 2
    li $t1, 0xc000
    sh $t1, 0x19a($t0)
    li $t1, 0x3fff
    sh $t1, 0x760($t0)
    sh $t1, 0x762($t0)
    li $t1, 0x2600
    sh $t1, 0($t0)
    sh $t1, 2($t0)
    li $t1, 0x400
    sh $t1, 4($t0)
    li $t1, 0xf
    sh $t1, 6($t0)
    sh $zero, 8($t0)
    li $t1, 1
    sh $t1, 0x188($t0)
    sh $t1, 0x190($t0)
    sh $t1, 0x1a0($t0)
    jr $t9
    li $v0, 1
