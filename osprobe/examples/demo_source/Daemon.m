// Demo Objective-C snippets with intentional unsafe patterns for source review.
#import <Foundation/Foundation.h>

void handle(NSString *userText, const char *cmd) {
    NSLog(userText);
    system(cmd);
    NSTask *task = [[NSTask alloc] init];
    (void)task;
}

int ioctl_handler(void *user, size_t len) {
    char kbuf[64];
    copyin(user, kbuf, len);
    void *p = IOMalloc(len * 4);
    return p != 0;
}
