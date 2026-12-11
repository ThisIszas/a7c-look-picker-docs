.syntax unified
.thumb
.section .text

@ Hook target: viewUnified2.so + 0x47ca2c
@   CmnViewModelWrpStlRecCapture::startStillCapture(int)
@ The core replaces the first 8 bytes with an absolute jump into this mod:
@   ldr.w pc, [pc, #0] ; nop ; nop ; .word (mod_base + entry)
@ The replaced bytes were:
@   e92d 41f0   stmdb sp!, {r4, r5, r6, r7, r8, lr}
@   4605       mov   r5, r0
@   af00       add   r7, sp, #0
@   2014       movs  r0, #20
@   2100       movs  r1, #0
@ so the prologue has to be replayed and the body continues at +0x47ca34.
.balign 4
.global ss_shutter_trampoline
.hidden ss_shutter_trampoline
.thumb_func
ss_shutter_trampoline:
    @ r0 = this, r1 = argument, lr = caller of startStillCapture
    push.w {r4, r5, r6, r7, r8, lr}
    mov   r4, r0
    mov   r5, r1
    movs  r0, #2                  @ BEEP_ID_SHA
    ldr   r1, .Lbeep_play
    blx   r1
    mov   r0, r4
    mov   r1, r5
    pop.w {r4, r5, r6, r7, r8, lr}
    @ replay the original prologue, then continue in the original function
    push.w {r4, r5, r6, r7, r8, lr}
    mov   r5, r0
    add   r7, sp, #0
    movs  r0, #20
    movs  r1, #0
    ldr   pc, .L_back_to_capture
.align 2
.Lbeep_play:
    .word 0x05d00000 + 0x41f81f   @ libObj.so AppWidgetBase::beepPlay(int)
.align 2
.L_back_to_capture:
    .word 0x155e6000 + 0x47ca38   @ viewUnified2.so startStillCapture + 12

@ Play one beep row of the camera beep table (id in r0).
.balign 4
.global ss_beep_play
.hidden ss_beep_play
.thumb_func
ss_beep_play:
    ldr   r1, .Lbeep_play2
    blx   r1
    bx    lr
.align 2
.Lbeep_play2:
    .word 0x05d00000 + 0x41f81f   @ libObj.so AppWidgetBase::beepPlay(int)

.section .note.GNU-stack,"",%progbits