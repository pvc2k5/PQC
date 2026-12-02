#ifndef MLKEM_ARENA_H
#define MLKEM_ARENA_H
#include <stddef.h>
void *mlkem_workspace_alloc(size_t size);
void mlkem_workspace_reset(void);
size_t mlkem_workspace_peak(void);
#endif
