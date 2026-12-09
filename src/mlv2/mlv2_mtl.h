/* Thumb entry points of the Mods tab artwork hook (mlv2_mtl.S).
 * Hidden visibility keeps the calls direct: the core image must stay free of
 * absolute, GOT and PLT relocations (checked by build_a7c.sh). */
#ifndef MLV2_MTL_H
#define MLV2_MTL_H
#include <stdint.h>

extern uint32_t mtl_arm(uint32_t bias) __attribute__((visibility("hidden")));
extern uint32_t mtl_lookup(uint32_t db, uint32_t k) __attribute__((visibility("hidden")));
#endif
