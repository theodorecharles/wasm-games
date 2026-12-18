// Avoid math header collisions with interpreter macros, and declare the
// allocator before template use. Keep the input checkout read-only.
#include <math.h>
#include <assert.h>
#include <squirrel.h>
void *sq_vm_malloc(SQUnsignedInteger);
void *sq_vm_realloc(void *, SQUnsignedInteger, SQUnsignedInteger);
void sq_vm_free(void *, SQUnsignedInteger);
