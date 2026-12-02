# Public release checklist

Source publication and executable publication have different prerequisites.
Check boxes only when the work has actually been verified. Automated tests do not
complete the legal review or the Premiere integration check.

The rolling `latest-build` public experimental prerelease is published automatically
from successful default-branch Windows builds, including packaged-app tests. This is
separate from the reviewed versioned-release process below; public availability does
not mark any review complete. It preserves the portable package's tools and notices.

## Source publication

- [x] Maintainer selected the standard MIT license; LICENSE and pyproject metadata agree.
- [ ] Gitleaks passes for the release commit and full available Git history; keep the build/release scan gates enabled.
- [ ] Review all Git history for credentials and personal data; enable GitHub secret scanning where available.
- [ ] Confirm personal reports, exported XML, sample footage and screenshots with real paths are absent from Git history.
- [ ] Run tests on Linux and Windows, including Python 3.11, the supported minimum.
- [ ] Review README, supported-media limitations, privacy notes, and issue templates.

## Executable distribution

- [ ] Latest Windows workflow passes tests and the actual packaged-app self-test.
- [ ] Launch on a clean Windows machine without Python or metadata tools on PATH.
- [ ] Test cancelling and closing a scan; reopen a saved review; verify Unicode filenames.
- [ ] Review distribution-inventory.json and its Windows version metadata, manifest and all runtime files/plugins; use docs/THIRD_PARTY_REVIEW.md.
- [ ] Include applicable full copyright/license notices for Python, Qt/PySide/Shiboken and transitive libraries, FFprobe and linked libraries, ExifTool/Perl runtime, tzdata, and any other bundled component.
- [ ] Include exact corresponding source and build/configuration materials required by each component's distribution terms. Verify source correspondence to the bundled hashes/versions.
- [ ] Verify Qt library replacement/relinking requirements and document the supported rebuild/replacement method.
- [ ] Put reviewed full license texts under licenses/; rebuild so they accompany the artifact.
- [ ] Complete the distribution review before publishing a versioned release. Experimental Windows artifacts and the rolling public prerelease are uploaded by successful builds while this review remains pending.
- [ ] Prepare a corresponding-source ZIP with completed distribution-review.json, exact distribution inventory hash, per-component rationale and material hashes; record the ZIP SHA-256. Primary-source collection alone is not completion. Do not substitute only moving upstream links.
- [ ] Run the manual draft-release workflow with the successful build run ID and reviewed source ZIP. It rejects missing project/upstream license materials and failed artifact self-tests.
- [ ] Review the draft assets and notes. Publish manually only after the checks above are complete.

Artifacts and GitHub Releases include checksums for integrity. Builds are not
code-signed; document Windows SmartScreen warnings without telling users to disable
security software. Signing can be added when a suitable certificate is available.
The build is pinned and records provenance; bit-for-bit reproducibility is not claimed.

## Premiere compatibility

- [ ] Follow README's import checklist and record results in PREMIERE_VALIDATION.md.
- [ ] Check long clips, constant and variable rates, mixed rates, linked audio, Unicode paths, excluded/undated clips, relinking, and save/reopen.
- [ ] Do not describe the exporter as verified or production-ready until these results exist.
