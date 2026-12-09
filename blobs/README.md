# blobs/

Put your own flash descriptor and Intel ME here before building:

```
./scripts/extract-blobs.sh my_chip_dump.bin
```

This creates `flashregion_0_flashdescriptor.bin` and `flashregion_2_intel_me.bin`.
They are ignored by git and must not be committed: the Intel ME firmware may not be
redistributed.
