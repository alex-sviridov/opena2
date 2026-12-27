# Known playtest failures

Failures that `python -m engine playtest` finds and that the loop cannot or should not fix. A signature listed here is shown in the batch's table but does not
make the exit code 1. An entry needs a documented quirk of the original or a stated limit of the player, with the link to the spec; it is never added to turn a
batch green. Signatures are the ones `results.json` prints: an exception as `Type at file in function`, a check by its name. Maps: `*` or a comma list.

| signature | maps | reason | spec |
|---|---|---|---|

(no entry yet: every failure of the monkey runs so far was an engine bug and is fixed)
