/* ILCE-7C FW 2.00: expose Sony's existing Soft Skin menu item.
 *
 * The Shooting Assist page already contains four child pointers. The fourth
 * is cmnViewSettingNodeRootSoftSkin. Stock firmware constructs the page with
 * child_count = 3. Change only that count in the live RAM node.
 */
#include <stdint.h>

#define PAGE_NODE_OFF 0x00d13740u
#define PAGE_CHILDREN_OFF 0x00b9523cu
#define PAGE_CONSTRUCTOR_COUNT_OFF 0x002f180cu

typedef struct {
    void **vtable;
    void **children;
    volatile int32_t child_count;
} NodePrefix;

/* Keep the reference address in a literal pool so RLC1 can relocate it. */
__attribute__((naked, noinline)) static uintptr_t view_base(void) {
    __asm__ volatile("ldr r0, 1f\n"
                     "bx lr\n"
                     ".p2align 2\n"
                     "1: .word 0x155e6000\n");
}

static int page_matches_stock(void) {
    uintptr_t base = view_base();
    volatile NodePrefix *page = (volatile NodePrefix *)(base + PAGE_NODE_OFF);
    void **expected_children = (void **)(base + PAGE_CHILDREN_OFF);
    volatile uint16_t *count_instruction =
        (volatile uint16_t *)(base + PAGE_CONSTRUCTOR_COUNT_OFF);

    if (*count_instruction != 0x2203u) return 0; /* movs r2, #3 */
    if (page->children != expected_children) return 0;
    if (!page->vtable || !page->children[0] || !page->children[1] ||
        !page->children[2] || !page->children[3]) return 0;
    return 1;
}

void soft_skin_on(int ignored) {
    volatile NodePrefix *page = (volatile NodePrefix *)(view_base() + PAGE_NODE_OFF);
    (void)ignored;
    if (page_matches_stock() && page->child_count == 3) page->child_count = 4;
}

void soft_skin_off(int ignored) {
    volatile NodePrefix *page = (volatile NodePrefix *)(view_base() + PAGE_NODE_OFF);
    (void)ignored;
    if (page_matches_stock() && page->child_count == 4) page->child_count = 3;
}
