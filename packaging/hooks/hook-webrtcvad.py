"""Override stdhook for webrtcvad when installed via webrtcvad-wheels."""
from PyInstaller.utils.hooks import copy_metadata

datas = []
for pkg in ("webrtcvad-wheels", "webrtcvad"):
    try:
        datas = copy_metadata(pkg)
        break
    except Exception:
        continue

hiddenimports = ["_webrtcvad"]
