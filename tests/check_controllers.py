# SPDX-License-Identifier: GPL-3.0-or-later
"""Checks the controller fixes against Batocera's own files. Needs lazy_loader.
Usage: check_controllers.py <batocera.linux checkout>"""
import importlib.util, os, subprocess, sys, tempfile, shutil
import xml.etree.ElementTree as ET
SRC = sys.argv[1]
TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "../system/add-ons/8BitBato/eightbitbato/controllers.py")
SHIPPED = SRC + "/package/batocera/emulationstation/batocera-emulationstation/controllers/es_input.cfg"
spec = importlib.util.spec_from_file_location("tool", TOOL); t = importlib.util.module_from_spec(spec); spec.loader.exec_module(t)
system = ET.parse(SHIPPED).getroot()

XB = {304,305,307,308,310,311,314,315,316,317,318}; XA = {0,1,2,3,4,5,16,17}
DB = set(range(304,319)); DA = {0,1,2,5,9,10,16,17}
P = t.Pad
def inp(item): return {(i.get("name"), i.get("type")[0], i.get("id"), i.get("value")) for i in item}
def shipped(guid, name, nth=0):
    return [i for i in system if i.get("deviceGUID")==guid and i.get("deviceName")==name][nth]
ok = 0
def check(cond, what):
    global ok
    if not cond: sys.exit("FAIL " + what)
    ok += 1; print("ok  ", what)

# 1. The generator must reproduce profiles Batocera recorded from real hardware
def same(pad, nth=0):
    s = shipped(pad.guid, pad.name, nth); g = t.build(pad, system)
    check(inp(g) == inp(s), f"reproduces Batocera's profile: {pad.name} {pad.guid}")
same(P("8BitDo Pro 2",5,0x2dc8,0x6006,0x0100,DB,DA))
same(P("8BitDo Pro 2",5,0x45e,0x28e,0x1130,XB,XA))
same(P("8BitDo SN30 Pro+",5,0x2dc8,0x6102,0x0100,DB,DA))
same(P("8Bitdo SF30 Pro   8BitDo SN30 Pro+",3,0x2dc8,0x6002,0x0111,DB,DA), 1)
same(P("8BitDo Ultimate Mini Wired for Xbox",6,0x2dc8,0x2019,0x0102,XB|{167},XA))
same(P("Microsoft X-Box One pad",6,0x2dc8,0x2000,0x0106,XB|{167},XA))
# the 2C has the same report layout as the Ultimate 3-mode; compare under its own shipped entry
c = P("x",5,0x2dc8,0x901b,1,DB,DA)
check(inp(t.build(c,system)) == inp(shipped("05000000c82d00001b30000001000000","8BitDo Ultimate 2C Wireless")), "Ultimate 3-mode Bluetooth equals the Ultimate 2C layout")

# 2. Whole tool against a fake Batocera, then Batocera's real launcher lookup
def block(pad):
    def bm(s):
        v = sum(1<<i for i in s); w=[]
        while v: w.append("%x"%(v&(2**64-1))); v >>= 64
        return " ".join(reversed(w)) or "0"
    return (f"I: Bus={pad.bus:04x} Vendor={pad.vid:04x} Product={pad.pid:04x} Version={pad.ver:04x}\n"
            f'N: Name="{pad.name}"\nP: Phys=aa:bb\nU: Uniq=11:22\nH: Handlers=event5 js0\nB: EV=1b\nB: KEY={bm(pad.keys)}\nB: ABS={bm(pad.axes)}\n')
root = tempfile.mkdtemp()
for d in ("proc/bus/input","usr/share/emulationstation","userdata/system/configs/emulationstation","etc/bluetooth"): os.makedirs(f"{root}/{d}")
shutil.copy(SHIPPED, root+"/usr/share/emulationstation/es_input.cfg")
open(root+"/etc/bluetooth/input.conf","w").write("[General]\nClassicBondedOnly=true\n")
def run(*a): 
    r = subprocess.run([sys.executable,os.path.join(os.path.dirname(TOOL),"../8bitbato"),"controllers",*a],env={**os.environ,"PADS8BITDO_ROOT":root},capture_output=True,text=True)
    if r.returncode or r.stderr: sys.exit(r.stdout+r.stderr)
    return r.stdout
def connect(*pads): open(root+"/proc/bus/input/devices","w").write("\n".join(map(block,pads))+"\n")
user = root+"/userdata/system/configs/emulationstation/es_input.cfg"

ult_24g = P("Microsoft Xbox Controller",6,0x2dc8,0x201b,0x0123,XB|{167},XA)
ult_bt = P("8BitDo Ultimate 3-mode Xbox",5,0x2dc8,0x901b,1,DB,DA)
sn_usb = P("8Bitdo SF30 Pro   8BitDo SN30 Pro+",3,0x2dc8,0x6002,0x0111,DB,DA)
sn_x = P("8BitDo SN30 Pro+",5,0x45e,0x28e,0x1130,XB,XA)
m30_x = P("8BitDo M30 gamepad",5,0x45e,0x28e,0x1130,XB,XA)
m30_d = P("8BitDo M30 gamepad",5,0x2dc8,0x651,0x0100,DB,DA)
n64_bt = P("8BitDo N64 Modkit",5,0x2dc8,0x2869,0x0100,DB,{0,1,2,5,16,17})
n64_usb = P("8BitDo N64 Modkit",3,0x2dc8,0x2869,0x0111,DB,{0,1,2,5,16,17})
keyboard = P("8BitDo Retro Keyboard",3,0x2dc8,0x5200,0x0111,set(range(1,120)),set())

import glob; sys.path[:0] = [p for p in glob.glob(SRC + "/python-src/*") if os.path.isdir(p)]
try:
    from batocera_launch.devices.controller import _find_input_config
except ImportError as e: sys.exit(f"cannot import Batocera's launcher: {e}")
def launcher(pad):
    roots = ([ET.parse(user).getroot()] if os.path.exists(user) else []) + [system]
    try: return inp(_find_input_config(roots, pad.name, pad.guid))
    except Exception: return None
def ids(x): return {n:(k,i) for n,k,i,v in x}

before = ids(launcher(ult_24g))
check(before["pagedown"]==("b","5") and before["select"]==("b","6"), "reproduced: Ultimate 3-mode 2.4G gets the wrong stock profile (LB acts as RB, RB as Select)")
check(launcher(ult_bt) is None, "reproduced: Ultimate 3-mode Bluetooth has no stock profile")
check(ids(launcher(sn_usb))["hotkey"]==("b","2"), "reproduced: SN30 Pro+ USB Home button mapped to a dead button")
connect(ult_24g,ult_bt,sn_usb,sn_x,m30_x,m30_d,n64_bt,n64_usb,keyboard)
print(run("status")); print(run("apply"))
a = ids(launcher(ult_24g)); check((a["b"],a["pageup"],a["select"],a["hotkey"])==(("b","1"),("b","5"),("b","7"),("b","9")), "fixed: Ultimate 3-mode 2.4G")
check(ids(launcher(ult_bt))["hotkey"]==("b","12"), "fixed: Ultimate 3-mode Bluetooth")
check(ids(launcher(sn_usb))["hotkey"]==("b","12"), "fixed: SN30 Pro+ USB Home button")
check(launcher(n64_usb)==launcher(n64_bt), "N64 Mod Kit over USB matches Bluetooth")
check(launcher(m30_x)==inp(shipped(m30_x.guid,m30_x.name)), "M30 X-input keeps Batocera's profile")
written = ET.parse(user).getroot()
check(not any("Keyboard" in i.get("deviceName") for i in written), "keyboard is ignored")
size=os.path.getmtime(user); run("apply"); check(os.path.getmtime(user)==size, "second run changes nothing")
check("share one ID" in run("status"), "warns about pads sharing one ID")
# user's own mapping is respected
r=ET.parse(user); e=[i for i in r.getroot() if i.get("deviceGUID")==ult_bt.guid][0]
[i for i in e if i.get("name")=="a"][0].set("id","4"); r.write(user); run("apply")
check(ids(launcher(ult_bt))["a"]==("b","4"), "own mapping kept"); run("apply","--replace")
check(ids(launcher(ult_bt))["a"]==("b","1"), "--replace overrides it")
run("pairing","on"); run("pairing","on"); check(open(root+"/etc/bluetooth/input.conf").read()=="[General]\nUserspaceHID=false\nClassicBondedOnly=true\n","pairing on")
run("pairing","off"); check("Userspace" not in open(root+"/etc/bluetooth/input.conf").read(),"pairing off")
rep=root+"/r.txt"; run("report",rep); check("11:22" not in open(rep).read() and "aa:bb" not in open(rep).read(),"report hides addresses")
run("remove"); check(len(ET.parse(user).getroot())==0,"remove takes out every profile")
print(ok,"checks passed")
