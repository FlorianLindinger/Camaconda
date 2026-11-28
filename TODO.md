============================================
================= CAMACONDA ================
============================================

add a sceond "gold arrow" in another color. i guess black

i menat that the power bar should show at the the cbar gradient along the bar. or is that expensive? with a 1to1 coreespondance of coloras on bar and image

in 3d gaussian gird. make hidden line more distinct form visible ones. maaybe black for hidden

is fit performance and outcome as good as it gets as a comprobise of those? or shiuld i put in an effort slider for the tradooff? 

make the metrics support up to 24h

test and validate m2




"""
No camera source files are missing. The Boson SDK can stay out of Git. Camaconda already has the code it needs for Boson video and serial control.
Before committing or publishing
- The current main and staged changes contain no Boson SDK files. The local origin/dev tracking ref still contains the SDK source, DLLs, and license PDF. I didn’t verify whether that branch is still on the server. Pushing main alone would leave dev as it is.
- The tracked [Windows shortcut](/%USERPROFILE%/Documents/Repositories/Camaconda/main.py - Verknüpfung.lnk) contains absolute paths specific to your machine. Keep it local. The untracked .vscode/settings.json contains only Pyrefly settings and is fine to share if you want team-wide strict checking. Captures, calibration, and GUI state are already ignored.
- The Seek backend says it was ported from libseek-thermal. The repository lacks the upstream copyright and MIT permission notice. Include them with the port before distributing it. Upstream license
What each camera needs on this PC
Camera	What’s needed
FLIR Boson	A Windows USB video device for the image and a COM port for FFC and serial-number commands. pyserial is installed.
FLIR / Point Grey	The FlyCapture2 DLL loaded successfully. For a Spinnaker camera such as Blackfly S, install Spinnaker and the matching vendor PySpin wheel. PySpin is absent from the Python 3.12 environment I checked. FlyCapture SDK · PySpin setup
DataRay WinCam	DataRay’s software and a registered 64-bit ActiveX control for this Python. I found no registered DataRay control. DataRay Python setup
Seek Thermal CompactPRO	pyusb and libusb are both missing. The camera also needs the WinUSB driver for USB device 289D:0011. I didn’t check its driver binding. Zadig
HIKMICRO Mini2 / generic USB cameras	Windows must expose the camera as a video device. The HIKMICRO backend expects the raw UVC stream. OpenCV is installed.
"""

go through config.py . move needed settings to camera
go thoguh .py files in cameras folder

ask if i shoulkb add more setting to config.py

check if warning popup on bottom right ar as i want. not misable if i come baclk and defintiey not missable if there. 

remove option to have messages at bottom bar. but have a warnig notifcation symbol appear if there is a warnign and have like a popup on side like the is on windwos with option to see waht it is if i hover or click on it and option to mark clear for a specic warnign or all warning. Make that the emssage appear there until closed that thing again and not auto disappera after time

have a beam profile from amongus as example image in readme

option to measure distance in image somehow. maybe persisten ruler? or measure dist button where i then lcik on 2 points and getr dsit and h dist and v dist?

more ideas gnerally. what did flir RE gui have?

test dead pixels functionaitly

make readme and send to kl

test wincam

do i want to move everything in sub folder that is not main.py and conifg and gitignore and cameras? ->src i gues

does it say what needed all for camera impelentation

how ot handle gitignoer for cmaera. defualt not sync unless whitelist?

fix the roi subemnu in sidebar

chelc if scrolling is nowhere anyoing and right clcikc and dobule click menu iseufull
are right click optns all usefull
are in title of tabs as meany settings as possible and remove from sidebar if psosible

"""
Yes, Camaconda’s plot menu can be customized in code. There’s no in-app menu editor right now.

We can hide or reorder entries, rename them, or add shortcuts like Reset axes, Set Y range, and Copy plot. In Metrics, right-click and double-click would both open the same customized menu.
"""

haver eervryhwer option to use roi or not for stuff. maybe not?

overkill?
have separcee color option in ROI. hm. ROI needs kind of all option of display that are for full. shoudl i just copy all over or have all separate with options to follow or kind of get rid of complicaiton and use either or or zoom? if speare it would still be nice to have option to follow full cmap
move the color stuff in distaply under a color subcategrtoy. Have a copy of the color subcatorgy under the fit tab but not in subcatregroy but 

fit vlaues jiggle in bottom bar

make spome plots not hortzonaly moveable and resible. like metric and profile?

think about sidebar ordering and subgrouping

draggable tabs fixing. also for metrics. ask what options are

does disconnecting boson work`?

wincam features

check default values

add toggleable maximum point shown and i guess a setting for pixel blur applied before finding max if cheap

i guess toggleable if scrollable zoom view in full image is roi or if roi sqare is ROI

get FLIR's Spinnaker SDK  fromp that camera softawre

have popup with manual information and option to close and never show again indicated by existance of file or setting or sometihng. do i want to somehow add that to pyappte,plate. might as well
Indicate Minimum pixel for fit or disable minimum 
Position again time 
Min button like max button also for the intensity profile plot (metrics plots have it)
Look at what bhaswar did and maybe take stuff over

i dont seee roi? -> use roi setting hidden. kind of disable tab if not used or indicate not enabled?







check notes google

 slider for camera integration on bottom?

auto go down integration time if available and setting enabled and above 90% -> ~70% + indicaiton that that happend

pbars "%" as "[%] below number to savve hspace

warning for not succesful image like actually getting <=1hz? other color of banner

set boson effective what campus

dont say in title the camera

default all rulers on




check boson functionaly with open api

how to swithc betwen low gain and high gain mode

add a code that runs on connect for cam in cameras?

check:
Scene Dynamic Range	Up to 140 °C (high gain)
Scene Dynamic Range 320 × 256 640 × 512
to 150 °C (high gain) to 350 °C
(low gain)
to 140 °C (high gain)
Data before AGC (16b, output resolution = sensor resolution)
• Data after AGC (8b, output resolution = sensor resolution)
need AGC ?
# https://flir.custhelp.com/app/answers/detail/a_id/3387/related/1
# 1.6.1.2 FLR_CAPTURE_FILE_TYPE_E — <INT_32>
# FLR_CAPTURE_NONE = 0
# FLR_CAPTURE_JPEG = 1
# FLR_CAPTURE_PNG = 2
# 1.6.1.3 FLR_CAPTURE_STATE_E — <INT_32>
# FLR_CAPTURE_READY = 0
# FLR_CAPTURE_IN_PROGRESS = 1
# bosonReboot
# bosonSetFFCMode
# bosonGetOverTempThreshold
# bosonGetOverTempEventOccurred

ask it if it knows more features from boson SDK or other sdks that allow to do sotuff or get info from camera

add 1/e2 horizonal line to profile

make ROI image also black for no connection if it is not

button to connect and disconnect. differnet image for nost running and not connect

add back saving poath selector

have in advanced an option to change the cmaera 0% 100% value that is synced with file. maybe also button to open current camera folder

button to open output folder

add style to total window. maybe just dark theme
ask AI for few vraaiotn to try

is coding convention and gui convention as reasonable as possible?

tabs areas doesnt seem to be able to close quite small horzontally

foreward backward button for settings? kind of not?bc unintiutive

ideas for changes in GUI

how to add option how to name a saved file and where? prompt? toggle if prompt or number? toggle for replace or auto add numnber.
some way to add date? but kind of in name anyway? ask AI what would be most normal or practical

are inputs sanitized enough?

some kind of reference number for image sides

# roi image selection. cut to that button. zoom in and out where x is set. add remove grid....
some way to zoom in on a point and zoom in on roi center

# display release version somewhere

# maybe spoaklshj screen should show version generally