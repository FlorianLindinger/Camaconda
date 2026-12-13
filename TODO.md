============================================
================= CAMACONDA ================
============================================

top default x,y of fit and avg width
default off: full image peak signal
defualt bottom: roi peka signla, roid avg signal, roi sum signal
clipped off.

turn default on beam contour 50 and 13% and coordinate on edges.

make the coordinates go from bottom left to bottom right. also for vertical psoiton in metircs and bars and so on

show a tab tooltop when hoving over a tab in tab bar

remove the alignemtn tab. remove the offline tab. remove the calc tab

i want metrics to be own settings subtab

in metrics default off: peak pixel horzonal and vertical

when it Dsigma4 or d80 preferable over gaussian fit?

scrollling in setting gui was laggy. i was in metrics tab with 6 metrics runnung at 10-20 fps

add tooltoip for "match signal bar to image colors". maybe make that more a dropdwon explaining what the tow options are instead

is zoomed the default mode? make it if not

i guess in zoomed mode it should not call the "full image" tab "full image"

make highlight saturewd pixels default off since the defautl cmap is hinglihgtinh it alredy

renamed "Colors" in setting to "Color map"

does hihglihgt satured pixels work? it is not white?

add more tooltips where you think they are usefull

remove the measuremtn quality reporting part from the settings

rename "Disable high signal..." to "disable .... banner"
add setting in advanced: disable high signal warning print. defautl: print should be enabled

make the "fps" red if they are limited by anything and report that thing on hover

in top and bottom bar cna i have individual hover messages and not just summary for whole bar?

report the metrics fps next to setting the max metrics fps. Remove the setting and implementation for metrics fps in the bars

have the "Near fit limits" warning only on bars that have fit stuff on them

x range button in metric appears with "..."
rename "reset all" to reset

make appearance of all buttons same in all tabs. eg the fix button is different to "Auto Y"

reorder the within tabs settings by most likely needed regularly on left so that in case of not enought space they still shwo them. I guess the metrics fps should still be on left always and the max fps should be not there

remove shortcuts for ctrl H.

check if dead pixel with ctrl + click is problamtic. maybe rarer shortuct
add in settings a button to show 3 images as image popup with all dead pixels with the current iamge as input. the comparsion of orignal image and after dead pixel and the difference.

make it combin in the bars: roi max mean and sum into sioemthing more comaprct if multiple enabled

i guess i want to rename signal back to power where that was changed

any imporvemtn ideas for settings gui and settings in genral?

default measure disanc button off and zoom roi +- off. 

show how to convert tiff to mp4 movie in readme

add setting to save recodrds also as mp4. default on

add an important settings subsetting section and fill it with reasonable defaults. in advanced add a way to change what is in important settings and their order

change "record while minimized" to "record while not shown"

it faisl to give GUI the right icon



copy reasonable buttons from metrics also to profile tabs. are there other good transfers between any tabs?

rename "3d heights map" to 3D

put metrics as default second tab and 3d before m2

what does readoutorder do and do i need the setting?

add a measuremnet quilty option offered to top and bottom bar. default on ontop. there it should briefly say the problems and more detail under tooltip on it

why warning: Connected to OpenCV camera 1
2026-12-13 23:08:31 [Warning] No camera serial number. Preferences depend on the device path or source and may change after reconnecting.
First time with generic camera: camera exposure set to its minimum (-13 OpenCV units).
2026-12-13 23:08:37 [Warning] Skipping fit overlay (639.4766584691054, 76.49966783619331, 142710.6815433813, 103.61611977582805, -0.2816714116614848): invalid or impractical ellipse geometry
2026-12-13 23:08:41 [Warning] Skipping fit overlay (398.91992812122896, 123.52265945933635, 64345318.24523626, 112.6734316907359, -0.4065053707180795): invalid or impractical ellipse geometry
2026-12-13 23:08:51 [Warning] Signal above 99 %: 99.2 %
2026-12-13 23:08:51 [Warning] Signal was above 99 % for 0.0 s, highest: 99.2 %

think aobut default bar values

make hidden tabs leftbound button

make top bottom bar defautl 11pt

do i still ned "?" button

review sideclikc options in metrix and full image and general

option in metrix to have labs on lefr right and both. default right 

for metrics arrage it shoudl orefer 3 ontop of each otehr over 2 on left and one tall on right. kind of prefer symmetry generally

add next to the output terminal clear button a toggle line break buztton. default line break

think about: "Check conditions" button

change the color of max min fixed lines in metrics to stikc out more

the background grid in metrics is glitchy loking by doing small movements

change the readme to be professional
is it ready for PR to main and first release?

create a captures folder icon to replace the default folder icon

commit with appropriate commit message and merge with pr to main
does disconnecting the Boson work?

test Boson
test WinCam
test Point Grey

test and validate every tab and setting

check default values

test dead pixels functionality

how to switch between low gain and high gain mode
think about what I want as default

test camera performance on battery low-power mode

look at the camera implementation code

--- Medium: release and sharing ---

check if I can upload to Git

make README 
send to KL

have a beam profile from among us as example image in README

--- Low: usability polish ---

think about sidebar ordering and subgrouping
move sidebar settings around

put as many settings as possible in the tab titles and remove them from the sidebar if possible

check if right-click and double-click menus are useful

check that scrolling/zooming is nowhere annoying


