# Pending maintenance

Nothing pending.

## Done: models/large-v3 deleted on 2026-11-12

Agreed with the user on 2026-10-07: keep large-v3 while the dictation tool is tuned, re-measure, delete if it
is not better than large-v3-turbo. The user confirmed the deletion on 2026-11-12 (2.9 GB freed).

Last measurement before deleting (`benchmark.py`, 28 recordings with a confirmed text):

| setup | words wrong | letters wrong | seconds per recording |
|---|---|---|---|
| turbo + Iraqi hint (in use) | 21.1% | 7.3% | 0.83 |
| large-v3 + Iraqi hint | 23.3% | 11.2% | 1.93 |

`maintenance_check.py` stays: it now just reports that large-v3 is gone. If large-v3 is ever downloaded
again, the same rule applies (25 checked recordings; turbo within 1 point -> delete).
