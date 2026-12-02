# Changelog

## Unreleased

- Recover missing clip durations and dimensions from alternate metadata; retain every selected source in XML, using clearly labeled metadata placeholders when needed and matching preview timing. Unknown duration gets a temporary five-second entry. Treat malformed optional stream timing and rotation as review notices.
- Restore the scanned-footage search bar across both visual and metadata review tabs, filtering filenames and camera sources without changing timeline inclusion.

- Export unusual source timing and display properties with explicit review/XML notices instead of blocking; report blocking metadata errors across all included clips before saving.

- Allow rotation metadata in XML export with orientation review notices and portrait sequence dimensions for quarter-turn sources.

- Preserve multiple source audio streams in XML export with linked per-channel tracks and per-stream sample rates.

- Match actual native DLL versions to upstream references, detect historical notice mismatches, collect native source candidates, and record binary input origins without host paths.

- Package Windows builds as a portable folder with replaceable libraries, original upstream notice collections, complete file/version inventory and primary-source review tooling.

- License original project code under the standard MIT license.

- Correct ranking for grouped embedded recording dates; retain malformed date candidates.
- Add camera timezone selection, safe scan cancellation, and save/discard prompts.
- Validate saved sessions before display and permit manual dates on undated clips.
- Protect source media from export destinations and neutralize spreadsheet formulas.
- Reject XML media layouts/timing properties not yet supported.
- Add exact export order review and a bounded, scrollable timing explanation.
- Add release input pins, runtime inventory, hashes, packaged self-test, and draft-release gates.
- Document privacy, limitations, contributor workflow and remaining release checks.
