# Does the voice say technical terms right?

Only a person can tell. **Nobody has listened yet:** the list was made from how the terms are said, not from hearing the voice say them.

| Date | Voice | Terms | Said right | Listeners agree | Kappa | Changed |
|---|---|---|---|---|---|---|
| - | - | - | - | - | - | - |

## How to do it

It takes two people about 45 minutes each. Both should know the words, for example two developers.

1. `uv run hv voice-sheet` says how many characters it would use: about 10,500, or $0.42 at ElevenLabs' list price. `uv run hv voice-sheet --yes` speaks them and writes a page to `.ci-local/voice-sheet/`. To begin small, add `--group databases`.
2. Send each listener that folder. They open `voice.html`, play each sentence and mark every term in it. **They do it separately**, and save their results.
3. `uv run hv voice-sheet --results asha.json --results ravi.json` gives the share said right and how far the two agree. The mark to reach is 98%.
4. Add `--apply` to write the respellings they typed for the terms both found wrong. `--yes` then speaks only the changed ones again.
5. Add a row to the table above, also when the mark is missed.

The backup voice needs a sheet of its own: `uv run hv voice-sheet --backup --yes`.
