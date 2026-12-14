# Project instructions

## Stock OS must remain read-only

Never modify the stock OS by remounting its overlay, lower root filesystem or
boot filesystem writable. Do not use `overlayroot-chroot` or an equivalent
method to bypass this rule. Keep application changes and diagnostic artifacts
in writable application/data storage. This restriction also applies while
debugging or testing on the physical instrument.

## Shared GR-2 hardware reference

Whenever development reveals reusable information about GR-2 internals, add it
to the shared hardware document at
`../grainbrick-gr2/docs/GR2_INTERNALS_REFERENCE.txt`.
If that checkout moves, locate `docs/GR2_INTERNALS_REFERENCE.txt` in the sibling
projects before creating a duplicate. Record the firmware/hardware context,
evidence and validation limits; distinguish analyzed behavior from physical
observations. Keep private operational infrastructure out of that document.
