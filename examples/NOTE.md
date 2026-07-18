# About this folder

`Red_Herring_Prospectus_REDACTED.docx` is the redacted output for the
assignment's source document (a public SEBI Red Herring Prospectus).

The original, un-redacted source document is **not committed here** —
drop your own `.docx` in this folder and point
`redact_docx_pipeline.sh` at it to reproduce the output, e.g.:

```bash
./redact_docx_pipeline.sh examples/Red_Herring_Prospectus.docx \
    examples/Red_Herring_Prospectus_REDACTED.docx --no-generic-names
```
