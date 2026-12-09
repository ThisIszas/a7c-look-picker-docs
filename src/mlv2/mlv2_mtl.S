/* Mods tab artwork hook for the Sony ILCE-7C (alpha 7C) FW 2.00 (39119_05.2021111501).
 *
 * The firmware draws a menu tab by asking the tab node for a resource id and then
 * resolving that id inside one of the uxc image containers. The resolution ends in
 * the alcor index search of libObj.so, which on this firmware is the function at
 * ELF offset 0x7f0656:
 *
 *   0x7f0656  push {r3-r7, lr}
 *   0x7f0658  add  r7, sp, #0
 *   0x7f065a  mov  r5, r1          ; r5 = resource index
 *   0x7f065c  mov  r4, r0          ; r4 = container database
 *   0x7f065e  bl   0x7f0626        ; r0 = entry count
 *   0x7f0662  cmp  r5, r0          ; <- the original continuation point
 *
 * We overwrite that prologue with an absolute jump to mtl_entry. The twelve bytes
 * carry the target address as a literal, so no code cave is needed (libObj.so has
 * no usable RX padding on this firmware). mtl_entry either answers with the Mods
 * tab artwork record that core.c built, or it replays the original prologue and
 * continues at libObj+0x7f0662; the body of the original function is never touched.
 *
 * Position independence: the core image is linked at address 0 and loaded anywhere,
 * so every reference below is PC-relative. The runtime addresses of the original
 * helper and of the continuation point are computed by mtl_arm from the libObj.so
 * bias and stored in mtl_slots; core.c verifies them against its own constants
 * before it writes the jump.
 */
.syntax unified
.thumb

.equ MTL_ASM_LIBOBJ_BASE, 0x05d18000
.equ MTL_ASM_HELPER_OFF,  0x7f0626
.equ MTL_ASM_CONT_OFF,    0x7f0662

.section .text.mtl_code, "ax", %progbits
.align 2

/* Runtime slots: written once by mtl_arm, read by the hook handler. */
.global mtl_slots
.hidden mtl_slots
mtl_slots:
mtl_slot_helper:  .word 0    /* +0  libObj+0x7f0626 | 1 : entry count helper */
mtl_slot_cont:    .word 0    /* +4  libObj+0x7f0662 | 1 : original continuation */
mtl_slot_entry:   .word 0    /* +8  mtl_entry | 1                       */
mtl_slot_self:    .word 0    /* +12 the runtime address of mtl_slots    */

/* Hook handler. Entered with a jump, so lr still belongs to the firmware. */
.global mtl_entry
.hidden mtl_entry
.thumb_func
mtl_entry:
    push    {r3, r4, r5, r6, r7, lr}
    add     r7, sp, #0
    mov     r4, r0                  /* container database */
    mov     r5, r1                  /* resource index */
    bl      mtl_lookup              /* r0 = our record offset, 0 = not ours */
    cmp     r0, #0
    beq     1f
    pop     {r3, r4, r5, r6, r7, pc}
1:
    adr     r1, mtl_slots
    ldr     r2, [r1, #0]            /* entry count helper */
    mov     r0, r4                  /* the helper reads the database from r0 */
    blx     r2
    adr     r1, mtl_slots
    ldr     r3, [r1, #4]            /* original continuation */
    bx      r3

/* Prepare the runtime slots for a given libObj.so bias.
 * In : r0 = bias (live libObj.so base - 0x05d18000)
 * Out: r0 = runtime address of mtl_slots */
.global mtl_arm
.hidden mtl_arm
.thumb_func
mtl_arm:
    adr     r1, mtl_slots
    ldr     r2, =MTL_ASM_LIBOBJ_BASE
    add     r2, r2, r0              /* live libObj.so base */
    ldr     r3, =MTL_ASM_HELPER_OFF
    add     r3, r2, r3
    orr     r3, r3, #1
    str     r3, [r1, #0]
    ldr     r3, =MTL_ASM_CONT_OFF
    add     r3, r2, r3
    orr     r3, r3, #1
    str     r3, [r1, #4]
    adr     r3, mtl_entry
    orr     r3, r3, #1
    str     r3, [r1, #8]
    str     r1, [r1, #12]
    mov     r0, r1
    bx      lr

.extern mtl_lookup
