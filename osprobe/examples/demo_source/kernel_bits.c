/* Demo "kernel" snippets with intentional unsafe patterns for source review. */
#include <stdio.h>
#include <string.h>

void handle_packet(char *user, size_t n) {
    char buf[32];
    /* BUG: unbounded copy from untrusted input */
    strcpy(buf, user);
    sprintf(buf, "pkt=%s", user); /* BUG: sprintf into fixed buffer */
    (void)n;
}

void legacy_login(void) {
    char name[16];
    gets(name); /* BUG: gets() */
}
