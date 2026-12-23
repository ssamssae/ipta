"""sounddevice 와 함께 64비트 PortAudio 만 EXE 에 넣는다.

PyInstaller 기본 훅은 sounddevice 꾸러미의 PortAudio 를 모두 넣는다. 그 안의 *-asio.dll 에는
Steinberg ASIO SDK(GPLv3 또는 별도 계약)가 들어 있다. 입타는 ASIO 를 쓰지 않으므로 넣지 않는다.
"""
from pathlib import Path

from PyInstaller.utils.hooks import get_module_file_attribute

WHERE = "_sounddevice_data/portaudio-binaries"
folder = Path(get_module_file_attribute("sounddevice")).parent / WHERE
binaries = [(str(folder / "libportaudio64bit.dll"), WHERE)]
datas = [(str(folder / "README.md"), WHERE)]
