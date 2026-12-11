/* Holds one CoreMIDI client open until its standard input closes, so the
 * system's MIDI server never reaches its idle exit while the CoreMIDI cases
 * run. Prints READY once the client exists, or the OSStatus and exits 1 when
 * CoreMIDI refuses it. */
#include <CoreMIDI/CoreMIDI.h>
#include <stdio.h>

int main(void) {
    MIDIClientRef client = 0;
    OSStatus status = MIDIClientCreate(CFSTR("btrc test MIDI server hold"), NULL, NULL, &client);
    if (status != noErr) {
        printf("FAILED %d\n", (int)status);
        return 1;
    }
    printf("READY\n");
    fflush(stdout);
    while (getchar() != EOF) {
    }
    MIDIClientDispose(client);
    return 0;
}
