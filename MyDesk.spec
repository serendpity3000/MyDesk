from PyInstaller.utils.hooks import collect_data_files

# Include only the interface font and its license from local assets.
datas = collect_data_files("docx") + [
    ("mydesk/assets/fonts/NunitoSans.ttf", "mydesk/assets/fonts"),
    ("mydesk/assets/fonts/OFL.txt", "mydesk/assets/fonts"),
]
app = Analysis(["mydesk/__main__.py"], pathex=[SPECPATH], datas=datas)
archive = PYZ(app.pure)
exe = EXE(archive, app.scripts, [], exclude_binaries=True, name="MyDesk", console=False)
bundle = COLLECT(exe, app.binaries, app.datas, name="MyDesk")
