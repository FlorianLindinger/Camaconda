# App TODO

%USERPROFILE%\Downloads\camaconda-social-preview.png




ORCID and DOI (about 15 minutes, free)
An ORCID is a permanent ID for you as an author. A DOI makes Camaconda citable. Do this before publishing 1.2.0, because Zenodo only archives releases made after you switch it on.

Register at orcid.org and copy your ID (0000-0000-0000-0000).
Send me the ID and I'll add it to CITATION.cff, or add this line yourself under your name, indented like family-names: orcid: "https://orcid.org/0000-0000-0000-0000"
Log in to zenodo.org with GitHub.
Open Zenodo's GitHub page and switch Camaconda on.
Publish 1.2.0 on GitHub. Zenodo then archives it and creates the DOI.
Zenodo gives one DOI per version and one for all versions. Put the one for all versions in the README and CITATION.cff.

Code signing
Option	Cost	Shown as publisher	For you?
SignPath Foundation	Free for open source	SignPath Foundation	Best fit
Microsoft Artifact Signing	From $9.99 a month	You	Individuals only in the US or Canada, organizations also in the EU
Certificate from a certificate authority	Usually a few hundred a year

Steps for SignPath

Publish 1.2.0 unsigned first. They require that the project is already released in the form to be signed, here the .exe.
Turn on two-factor login for GitHub, and later for SignPath.
Add a "Code signing policy" section to the README with their required sentence, who approves releases, and a privacy note.
Apply on signpath.org. Mention that the bundled Aravis files are unmodified open-source (LGPL) builds.
Once accepted, the build needs one more step: GitHub builds the .exe, you approve it at SignPath, and the signed file comes back. The proof of origin must then be made for the signed file.

-------------

should i add the center button to bar?

flir stuff with profile agiants line and suqare nad cirlce? or just power in curlce and so on. roi kind of does that
battery saving mode:
  Several measuring shapes (circle, box, line), each with its own mean, max and sum. FLIR has spot, box, line and ellipse tools. A circle for power in an aperture and a profile along a tilted line fit your TODO.


-------------

ask 6.3 for nice video
- [ ] Add an Among Us beam profile example to the README.
- review video
i want videos to be default cmap and not vids+still image
comapre with current if somethings missing
- make the video reverla amonguis pxiel thing but diguiested as raeldist beam profiel

ask 6.3 to make good readme





-------------

## Manual validation

- do i want that much expensive for metrics default? i guess i could just have size,peak,sum
- test screenshot result
- test snapshot result
- Test flir Beamprofiler
- test IDS
- test basler
- test wincam
- test boson. Think about gain mode if needed and default correct
- cheklc if it prompts to updaett
- [ ] Test adding a camera manually and review the camera implementations.
- [ ] Fill in the [device test record](../cameras/README.md#device-test-record) for each camera.
- [ ] Test disconnect and reconnect on Boson, WinCam and Point Grey. Check the warning, the first resumed frame and the interruption count on each device.
- [ ] Check how to switch between low and high gain.
- [ ] Verify dead-pixel correction on real images.
- [ ] Test camera performance on a slow PC and in battery-saving mode.
- [ ] Run an overnight recording and test sustained disk pressure.
- [ ] Reset the GUI and check every tab, setting and default in a typical session.
- [ ] Inspect an annotated snapshot and check the annotation numbers in Settings.
- Are all right click option optimal
- [ ] Review sidebar order and grouping. Move frequently used settings into tab headers where practical.

## Future

- [ ] Add named camera settings profiles.
- do full ai check again
- Update github title "Live beam profiler for FLIR Boson, PointGrey and other cameras" when more cams tested
- [ ] Send to KL.
