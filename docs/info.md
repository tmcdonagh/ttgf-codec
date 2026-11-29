<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

Work in progress. The finished chip is a mono I2S audio codec: delta-sigma
ADC and DAC with a hardened digital core (I2S slave, decimator, DAC
modulator) and hand-drawn analog on the same GF180 analog tile.

Current build (Task 1 spike): a LibreLane-hardened digital macro
(`spike_core`, a free-running toggle flip-flop) sits inside the analog
template and drives `ua[0]` at clk/2 through hand-drawn metal. It proves the
mixed-signal integration flow passes the Tiny Tapeout precheck.

## How to test

Spike build: hold `rst_n` low, then release it and apply a clock on `clk`.
`ua[0]` toggles at half the clock rate (3.3 V logic levels).
`ua[1]`..`ua[4]` are unconnected placeholders.

## External hardware

None for the spike build.
