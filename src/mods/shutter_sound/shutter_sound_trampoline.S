.syntax unified
.thumb
.section .text

@ Hook target: viewUnified2.so + 0x47ca2c
@   CmnViewModelWrpStlRecCapture::startStillCapture(int)
@ The core replaces the first 12 bytes with an absolute jump into this mod and
@ refuses the mod when the live bytes differ from the declared original ones,
@ so the twelve bytes below must be exact:
@   e92d 41f0   stmdb sp!, {r4, r5, r6, r7, r8, lr}
@   4605       mov   r5, r0
@   af00       add   r7, sp, #0
@   2014       movs  r0, #20
@   f504 ee9c  blx   181770   (operator new)
@ The 12 byte window ends in the middle of that 4 byte blx, so this trampoline
@ performs the allocation itself (by absolute PLT address, a relocated word)
@ and continues at +0x47ca3a, which is where the original code resumes.
@ The resume address carries bit 0 (Thumb), exactly like the working
@ look_picker trampoline: an even address would leave Thumb state and run the
@ Thumb code as ARM - that is what froze the camera in v1.
.balign 4
.global ss_shutter_trampoline
.hidden ss_shutter_trampoline
.thumb_func
ss_shutter_trampoline:
    @ r0 = this, r1 = argument, lr = caller of startStillCapture
    push.w {r4, r5, r6, r7, r8, lr}
    mov   r4, r0
    mov   r5, r1
    bl    ss_shot                @ the beep itself, on the model thread
    mov   r0, r4
    mov   r1, r5
    pop.w {r4, r5, r6, r7, r8, lr}
    @ replay the original prologue
    push.w {r4, r5, r6, r7, r8, lr}   @ stmdb sp!, {r4-r8, lr}
    mov   r5, r0                     @ mov r5, r0
    add   r7, sp, #0                 @ add r7, sp, #0
    movs  r0, #20                    @ movs r0, #20
    ldr   r2, .Lnew_plt               @ operator new() PLT
    blx   r2                         @ the original blx
    ldr   pc, .L_back_to_capture      @ the original code resumes at +0x47ca3a
.align 2
.Lnew_plt:
    .word 0x155e6000 + 0x181770   @ viewUnified2.so operator new() PLT stub
.align 2
.L_back_to_capture:
    .word 0x155e6000 + 0x47ca3b   @ viewUnified2.so startStillCapture + 15 (Thumb)

@ Play one beep row of the camera beep table.
@ AppWidgetBase::beepPlay(int) takes the id in r1, r0 is the unused widget
@ pointer: v1 had the two the wrong way round, so the sound engine got the
@ address of beepPlay as the beep id and looked up a row that does not exist.
.balign 4
.global ss_beep_play
.hidden ss_beep_play
.thumb_func
ss_beep_play:
    mov   r1, r0
    ldr   r0, .Lbeep_play
    blx   r0
    bx    lr
.align 2
.Lbeep_play:
    .word 0x05d00000 + 0x41f81f   @ libObj.so AppWidgetBase::beepPlay(int)

.section .note.GNU-stack,"",%progbits
