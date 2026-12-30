# pyinstaller PlugAndSee.spec  ->  dist/PlugAndSee(.exe)
from PyInstaller.utils.hooks import collect_all, copy_metadata

datas, binaries, hidden = [("plugandsee/web", "plugandsee/web"), ("arduino/PlugAndSee", "plugandsee/arduino/PlugAndSee")], [], ["serial.tools.list_ports"]
for pkg in ("pyocd", "libusb_package", "cmsis_pack_manager"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h
datas += copy_metadata("pyocd")

a = Analysis(["plugandsee/__main__.py"], pathex=["."], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["pytest", "tkinter"])
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, [], name="PlugAndSee", console=True, upx=False)
