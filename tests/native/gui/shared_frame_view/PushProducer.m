/* Publishes N frames and a terminator to a shared frame view, as fast as the
 * receiver's queue accepts them. Frame i is 64 + 2i by 16; the terminator is
 * 32 by 16. A full queue fails the timed send; the same frame is sent again. */
#import <Foundation/Foundation.h>
#import <IOSurface/IOSurface.h>
#include <mach/mach.h>
#include <servers/bootstrap.h>
#include <stdio.h>
#include <stdlib.h>

static kern_return_t publish(mach_port_t receiver, unsigned width) {
	IOSurfaceRef frame = IOSurfaceCreate((CFDictionaryRef)@{
		(id)kIOSurfaceWidth: @(width), (id)kIOSurfaceHeight: @16,
		(id)kIOSurfaceBytesPerElement: @4, (id)kIOSurfacePixelFormat: @((unsigned)'BGRA')
	});
	if (!frame) { return KERN_RESOURCE_SHORTAGE; }
	mach_port_t port = IOSurfaceCreateMachPort(frame);
	struct {
		mach_msg_header_t header;
		mach_msg_body_t body;
		mach_msg_port_descriptor_t right;
	} msg = {0};
	msg.header.msgh_bits = MACH_MSGH_BITS_COMPLEX | MACH_MSGH_BITS(MACH_MSG_TYPE_COPY_SEND, 0);
	msg.header.msgh_remote_port = receiver;
	msg.header.msgh_size = sizeof(msg);
	msg.header.msgh_id = 1;
	msg.body.msgh_descriptor_count = 1;
	msg.right.name = port;
	msg.right.disposition = MACH_MSG_TYPE_COPY_SEND;
	msg.right.type = MACH_MSG_PORT_DESCRIPTOR;
	kern_return_t sent = mach_msg(&msg.header, MACH_SEND_MSG | MACH_SEND_TIMEOUT, sizeof(msg), 0, MACH_PORT_NULL, 20, MACH_PORT_NULL);
	mach_port_deallocate(mach_task_self(), port);
	CFRelease(frame);
	return sent;
}

int main(void) {
	char service[128];
	unsigned count;
	if (scanf("%127s %u", service, &count) != 2) { return 1; }
	mach_port_t receiver;
	if (bootstrap_look_up(bootstrap_port, service, &receiver) != KERN_SUCCESS) { return 2; }
	unsigned refused = 0;
	for (unsigned i = 0; i <= count; i++) {
		unsigned width = i == count ? 32 : 64 + 2 * i;
		for (unsigned attempt = 0; ; attempt++) {
			kern_return_t sent;
			@autoreleasepool { sent = publish(receiver, width); }
			if (sent == KERN_SUCCESS) { break; }
			if (sent != MACH_SEND_TIMED_OUT || attempt == 1000) { fprintf(stderr, "frame %u: send failed 0x%x\n", i, sent); return 3; }
			refused++;
		}
	}
	printf("published %u refused %u\n", count, refused);
	return 0;
}
