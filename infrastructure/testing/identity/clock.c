/* The time of day, moved by a number of seconds a test can change while the server runs.
 *
 * Preloaded into the sign-in tests' Keycloak (keycloak.Dockerfile). It answers for the wall clock
 * only: timers and waits use the monotonic clock, which stays real, so the server keeps working
 * whatever the offset. The offset is text in /tmp/clock, a sign and ten digits ("+0000000600"),
 * mapped into memory, so writing over it in place takes effect at once.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stddef.h>
#include <sys/mman.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define DIGITS 10

static int (*real_clock)(clockid_t, struct timespec *);
static const char *text;

__attribute__((constructor)) static void prepare(void) {
    real_clock = (int (*)(clockid_t, struct timespec *))dlsym(RTLD_NEXT, "clock_gettime");
    /* Read-write, though it is only read: that makes the container's own copy of the image's file
     * now, so this maps the one a later write changes. */
    int file = open("/tmp/clock", O_RDWR | O_CLOEXEC);
    if (file < 0) return;
    void *found = mmap(NULL, DIGITS + 1, PROT_READ, MAP_SHARED, file, 0);
    close(file);
    if (found != MAP_FAILED) text = found;
}

static time_t offset(void) {
    if (text == NULL) return 0;
    time_t seconds = 0;
    for (int at = 1; at <= DIGITS; at++) {
        char digit = text[at];
        if (digit < '0' || digit > '9') return 0;
        seconds = seconds * 10 + (digit - '0');
    }
    return text[0] == '-' ? -seconds : seconds;
}

int clock_gettime(clockid_t id, struct timespec *now) {
    if (real_clock == NULL) prepare();
    int failed = real_clock(id, now);
    if (!failed && (id == CLOCK_REALTIME || id == CLOCK_REALTIME_COARSE)) now->tv_sec += offset();
    return failed;
}

int gettimeofday(struct timeval *restrict now, void *restrict zone) {
    (void)zone;
    struct timespec precise;
    int failed = clock_gettime(CLOCK_REALTIME, &precise);
    now->tv_sec = precise.tv_sec;
    now->tv_usec = precise.tv_nsec / 1000;
    return failed;
}

time_t time(time_t *where) {
    struct timespec now;
    clock_gettime(CLOCK_REALTIME_COARSE, &now);
    if (where != NULL) *where = now.tv_sec;
    return now.tv_sec;
}
