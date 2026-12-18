; Lantern Quay, a standalone LoROM game. One 16 x 11 pier per page of ROM.
.setcpu "65816"
.segment "CODE"

room = $00
player = $02
target = $04
lamps = $06
delay = $07
pad = $08
finished = $09
cell = $0a
tile = $0c
clock = $0d
board = $0200
map = $1000
wood = 1
water = 5
lamp = 9
gate = 13
sailor = 17

reset:
  sei
  clc
  xce
  cld
  rep #$38
  .a16
  .i16
  ldx #$1fff
  txs
  lda #0
  tcd
  phk
  plb
  stz room
  stz player
  stz target
  sep #$20
  .a8
  lda #$80
  sta $2100
  stz $4200
  stz $420c
  stz $2106
  stz $210b
  stz $210d
  stz $210d
  stz $210e
  stz $210e
  stz $212d
  stz $212e
  stz $212f
  stz $2130
  stz $2131
  stz $2133
  stz $2121
  ldx #0
palette:
  lda colors,x
  sta $2122
  inx
  cpx #32
  bne palette
  lda #1
  sta $2105
  sta $212c
  lda #$10
  sta $2107
  lda #$80
  sta $2115
  ldx #0
  stx $2116
upload:
  lda tiles,x
  sta $2118
  lda tiles+1,x
  sta $2119
  inx
  inx
  cpx #(tilesEnd-tiles)
  bne upload
  ldx #map
  stx $2116
  ldx #1024
clear:
  stz $2118
  stz $2119
  dex
  bne clear
  lda #1
  sta $4200
  stz clock

loadPier:
  lda #$80
  sta $2100
  stz finished
  stz delay
  ldx room
  lda counts,x
  sta lamps
  rep #$20
  .a16
  lda room
  xba
  tay
  sep #$20
  .a8
  ldx #0
copy:
  lda rooms,y
  sta board,x
  iny
  inx
  cpx #176
  bne copy
  ldx #0
draw:
  lda board,x
  jsr drawCell
  inx
  cpx #176
  bne draw
  ldx #17
  stx player
  lda #sailor
  jsr drawCell
  ldx #(map+32)
  stx $2116
  ldx #0
label:
  lda banner,x
  sta $2118
  stz $2119
  inx
  inx
  cpx #64
  bne label
  ldx #(map+32+pier)
  stx $2116
  lda room
  clc
  adc #(zero+1)
  sta $2118
  stz $2119
  jsr showCount
  jsr instruction
  jsr waitPad
  lda #$0f
  sta $2100

frame:
  jsr waitPad
  inc clock
  lda #12
  sta $2121
  lda clock
  and #$10
  beq warm
  lda colors+22
  sta $2122
  lda colors+23
  bra glow
warm:
  lda colors+24
  sta $2122
  lda colors+25
glow:
  sta $2122
  lda finished
  beq playing
  lda pad
  and #$10
  beq frame
  stz room
  jmp loadPier
playing:
  lda pad
  and #15
  bne held
  stz delay
  bra frame
held:
  ldy player
  lda delay
  beq step
  dec delay
  bra frame
step:
  lda #7
  sta delay
  lda pad
  and #1
  beq left
  iny
  bra move
left:
  lda pad
  and #2
  beq vertical
  dey
  bra move
vertical:
  lda pad
  and #4
  beq up
  tya
  clc
  adc #16
  bra index
up:
  tya
  sec
  sbc #16
index:
  sta target
  ldy target
move:
  sty target
  lda board,y
  cmp #water
  beq frame
  cmp #gate
  bne walk
  lda lamps
  bne walk
  lda room
  cmp #2
  beq victory
  inc room
  jmp loadPier
victory:
  inc finished
  jsr instruction
  jmp frame
walk:
  ldx player
  lda board,x
  jsr drawCell
  ldx target
  stx player
  lda board,x
  cmp #lamp
  bne paint
  lda #wood
  sta board,x
  dec lamps
  jsr showCount
paint:
  lda #sailor
  jsr drawCell
  jmp frame

; X is a packed board position. A is the first of four tiles in reading order.
drawCell:
  sta tile
  rep #$20
  .a16
  txa
  and #15
  asl
  sta cell
  txa
  and #$00f0
  asl
  asl
  clc
  adc cell
  adc #(map+3*32)
  sta cell
  sta $2116
  sep #$20
  .a8
  lda tile
  sta $2118
  stz $2119
  inc a
  sta $2118
  stz $2119
  rep #$20
  .a16
  lda cell
  clc
  adc #32
  sta $2116
  sep #$20
  .a8
  lda tile
  clc
  adc #2
  sta $2118
  stz $2119
  inc a
  sta $2118
  stz $2119
  rts

showCount:
  ldy #(map+32+score)
  sty $2116
  lda lamps
  clc
  adc #zero
  sta $2118
  stz $2119
  rts
instruction:
  ldx #(map+26*32)
  stx $2116
  ldx #0
line:
  lda finished
  beq hint
  lda done,x
  bra print
hint:
  lda goal,x
print:
  sta $2118
  stz $2119
  inx
  inx
  cpx #64
  bne line
  rts

waitPad:
  bit $4212
  bmi waitPad
vblank:
  bit $4212
  bpl vblank
  ldx #255
settle:
  dex
  bne settle
busy:
  lda $4212
  and #1
  bne busy
  lda $4219
  sta pad
  rts
ignore:
  rti

.include "constants.inc"
colors: .incbin "colors"
tiles: .incbin "tiles"
tilesEnd:
banner: .incbin "banner"
goal: .incbin "goal"
done: .incbin "done"
rooms: .incbin "rooms"
.segment "HEADER"
  .byte "LANTERN QUAY         "
  .byte $20,$00,$05,$00,$01,$01,$00
  .word $ffff,$0000
.segment "VECTORS"
  .word ignore,ignore,ignore,ignore,ignore,ignore,ignore,ignore
  .word ignore,ignore,ignore,ignore,ignore,ignore,reset,ignore
