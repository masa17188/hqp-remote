"""Imported first: finds the parts that come with the release (folder packages) and Microsoft's C++ runtime when Windows has none."""
import os,sys
H=os.path.dirname(os.path.abspath(__file__)); P=os.path.join(H,'packages')
if os.path.exists(os.path.join(P,'pedalboard_native.cp%d%d-win_amd64.pyd'%sys.version_info[:2])) and P not in sys.path: sys.path.insert(0,P)
if H not in sys.path: sys.path.insert(0,H)
if os.name=='nt':
    import ctypes; _q=os.path.join(P,'msvcp140.dll')
    if os.path.exists(_q) and (os.environ.get('HQPR_OWN_RUNTIME') or not os.path.exists(os.path.join(os.environ.get('SystemRoot',r'C:\Windows'),'System32','msvcp140.dll'))): ctypes.WinDLL(_q)
def avx2():
    """ZL Equalizer 2 is built for processors with AVX2"""
    try: return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))
    except Exception: return True
def mac():
    """the address by which Roon recognises this computer's zone: always the same, also after an update in a new folder"""
    import hashlib
    f=os.path.join(H,'mac.txt')
    if os.path.exists(f): return bytes.fromhex(open(f).read().strip())
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'SOFTWARE\Microsoft\Cryptography',0,winreg.KEY_READ|winreg.KEY_WOW64_64KEY) as k: g=winreg.QueryValueEx(k,'MachineGuid')[0]
    except Exception: import uuid; g=str(uuid.getnode())
    return b'\2'+hashlib.sha256(('hqp-remote workshop '+g).encode()).digest()[:5]
