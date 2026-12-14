============================================
================= CAMACONDA ================
============================================

mkae averages for snapshotalso in terms of seconds like bg. make it 1s default. i guess same for screencapture

add in dropdwon more options for snapshot saving. eg also tiff+png or numpy and so on. more common ones. same for recoding and remove then the chekcbox for "also safe mp4". add averaging window setting for recording with defualt 0. make empty for no max lenth limit recording and make that defautl

somehow have saem name for stabitliy and data log that one uindrstands that they belong.

for data log make it every 0.1s default
make it "empty" for until stopped there
wait log and stabitliy is not same? what is point of both?

make plots in stabiltiy not scrollable. i guess generally all line plots in app

add "if name is taken" settings also to recoding and screenshow. in gernal harmnoize setting options acreoos recodinrds and snaposhot and schreenshot and stabiltiy measurment

have again fit stuff under own subsettiung group. smae with stabitliy. i guess stabitliy needs some more settings there like metrics has settings there. remove y axis values option in metrics and make it always right. make it also always right for stabitliy tabn

are there more settings where i rather should set a default than give option?

in metrics settings under plots it showse the "D80 as ...." as slightly more to left than other checkmarks"

remve collapsible subsubsettings if they have only 3 or less entries-> make them not collapaslbe but i guess still subsubgroup if needed for clarity

make display again into a own subsetting group

make it also say "disavble high power messages for this camera" and make that setting also for a specfic camera
hm actually make both be remembered settings per camera and remove the note above "Not remembered"

when does it do read failures or recodigns dropped

make hte camera diagnsocs fierld copyable text. cant because so fast upodate i guess. make them only update u pto 5hz

remove "disconnect and reconnect" buttoin. remove "copy diagsnocs" button. ahe "include serial number" always on and remvoe settings. remove "run aquisition check"

add a kind of "report a problem or reuest a feaute" as a button in bar as option defuatl on

move in advanced settigns the "camera power scale" and "dead pixels" into their onw advanced settings subsetitngs. same with "camera diagnsotiscs". have report problem or requesat feaute be standalodn in advanced and ontop there

mkae sub sub groups and their visual sparation better visible in settings.

rename "Analyzed region (for all)" to just analyzed region. can i somehow indicate that the "average frams" in imortant settings (and i guess in camera) is only for visual disaply? is that actualyl true that all others have theior indeopendet averagaing option? how does that even worjk that metrics has different avaeraging from image and fit? is that a useful settings to have all independent or should i jsut have a main averaging setting except for short captues liek bg and screenshow which eitehr way go by secoinds and not number? 
but eg profiles also have averaging option. not sure what i should do. 

is it everywhere it toolstips and labels clear enought that values are after bg substraciton if that enabled? 

i guess for stabity measurment i want option of take every n-th value. but how does it actually work atm that it gets fit res a different times than normal res? and i guess i want global time and date in them. is stabitliy a good name? it is basicalyl long term measurment

replace "rec" with camera symbol and stop with red square liek camera stop

in stabiltiy i also want option to record images with

is there any way i can deal with camera self auto temp calibration like in boson that it wouod not destory a longterm measuremtn? no correciton is also not correct

when i press stop recording or stop stabitlyi run. then it should not report to dwindos notifcation. only when finsiht itself. change the appearnce in taskbar during those loinger measuremnt and maybe even as progess if possible. does it use the tempalte for all windwiows notificaiton adn taskabr alerting and all?

should i keep a blur for peak option?

i guess i want a test that no setting in scroll changeable and no line graph is scroll zoomable

make profile max fps defautl 30

it always says 3 diamter wwindwo crosses roi edge. why?

do fit pos also in µm if pixel size given
same as peak pos and similar. i guess everything

at what point is the interface getting red? shouild it do that for all banner staring values?

is fit fast enough to follow movement? cna i make it faster?

auto exposure settingh and toggle for bottom bar?

rename in top bar: "Quality" to "Quality problems". dont write "OpenCV units" there. make text there generally showert. remove the "Near fit limits" option since that is now covered by Quality. Shouldnt quitly report be red if problem?

make it update the metriocs fps as rarely as the bar ones. do they all properly average?

remove all changeing values with scrolling. eg in color map dropdown

add a smarter way for it to knwo if its camera limited or cpu limited. cant it tell if frame is waiting in buffer to be proecessed when next arrives?
also make good suggestiosn how to get faster dependign on settings like averaging decrease if not 1 or i guess metrics or soemthing. test what actually helps for this

show all fps numbers without decimal and rounden

remove max fps and clear from profile tabs. add a rememerber button (think of best name). that rememerb current one and plots it in grapjh. add a way to disable and enble with chekcbox and to recpature htat

make button ui in diff tab cleaner. i guess more comapct

mkae it not show specific settings in important settings if they are on bars. add an averaging option to bottom bar with default on. add take bg to important settigns. add camera selector to important settings 

make default message size only 3 lines

make it non wrap message defautl




-----------------------------

think aobut default bar values

do i still need "?" button

review sideclikc options in metrix and full image and general

think about: "Check conditions" button

is it ready for PR to main and first release?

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


