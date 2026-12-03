/* timeutil.h - monotonic microsecond clock (never wall-clock time, which can jump). */
#ifndef NM_TIMEUTIL_H
#define NM_TIMEUTIL_H

#include <stdint.h>

/* Windows: caches the counter frequency and asks for 1 ms timer resolution. Linux: no-op. */
void nm_timer_init(void);
void nm_timer_shutdown(void);

/* Microseconds from an arbitrary fixed point (QueryPerformanceCounter / CLOCK_MONOTONIC). */
uint64_t nm_now_us(void);

#endif /* NM_TIMEUTIL_H */
