/* timeutil.c - monotonic microsecond clock for Windows and Linux. */
#include "timeutil.h"

#ifdef _WIN32
#include <windows.h>
#include <mmsystem.h>

static LARGE_INTEGER g_freq;
static int g_have_freq = 0;

void nm_timer_init(void)
{
    QueryPerformanceFrequency(&g_freq);
    g_have_freq = 1;
    timeBeginPeriod(1);   /* select()/Sleep() wake-ups every ~1 ms instead of ~15.6 ms */
}

void nm_timer_shutdown(void) { timeEndPeriod(1); }

uint64_t nm_now_us(void)
{
    if (!g_have_freq) { QueryPerformanceFrequency(&g_freq); g_have_freq = 1; }
    LARGE_INTEGER c;
    QueryPerformanceCounter(&c);
    uint64_t f = (uint64_t)g_freq.QuadPart;
    uint64_t t = (uint64_t)c.QuadPart;
    /* split to avoid overflow of t * 1e6 */
    return (t / f) * 1000000ULL + ((t % f) * 1000000ULL) / f;
}

#else
#include <time.h>

void nm_timer_init(void) {}
void nm_timer_shutdown(void) {}

uint64_t nm_now_us(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000ULL + (uint64_t)ts.tv_nsec / 1000ULL;
}
#endif
