# Third-party notices — 입타 (Ipta)

입타의 앱 소스는 MIT 라이선스입니다(`LICENSE`). 아래 소프트웨어와 모델은 입타가 만든 것이 아닙니다. 저작권은 각 저작권자에게 있고, 각자의 라이선스를 따릅니다.

- 라이선스 글 전체는 `licenses/` 폴더에 있습니다. 각 원본의 해당 판에서 그대로 옮겼습니다.
- Mac: 앱 메뉴 「입타에 관하여」에 이 글이 나옵니다. 파일은 앱 안 `Contents/Resources/`에 있습니다.
- Windows: 설정 창의 「오픈소스 고지 보기」로 엽니다. EXE 안에도 같은 파일이 있습니다.
- 이 목록은 공개 배포 파일(Windows 0.1.34 EXE, Mac 0.1.33 DMG)을 열어 확인한 내용입니다. 빌드는 목록에 없는 파일이 들어오면 실패합니다(`licenses/components.json`, `Scripts/check_notices.py`).

이 앱은 음성을 업로드하지 않습니다.

## 한눈에 보기

| 이름 | 판 | 라이선스 | 들어 있는 곳 | 글 |
|---|---|---|---|---|
| whisper.cpp · ggml | Mac v1.7.5, Windows v1.7.6 | MIT | Mac, Windows | `whisper.cpp.txt`, `whisper.cpp-vendor.txt` |
| llama.cpp · ggml | b13355 | MIT | Mac, Windows | `llama.cpp-b13355.txt`, `llama.cpp-b13355-vendor.txt` |
| Llama Chat 웹 화면과 npm 꾸러미 | b13355 | MIT 외 여러 가지 | Windows | `llama.cpp-b13355-webui.txt` |
| BoringSSL | 0.20261208.0 | Apache-2.0 | Windows | `boringssl-0.20261208.0.txt` |
| LLVM OpenMP runtime | 22.1.8 | Apache-2.0 WITH LLVM-exception | Windows | `llvm-openmp-22.1.8.txt` |
| Silero VAD 모델 | v5.1.2 | MIT | Windows | `silero-vad-5.1.2.txt` |
| Python | 3.12.10 | PSF-2.0 외 | Windows | `python-3.12.10.txt`, `python-3.12.10-incorporated.rst`, `python-3.12.10-hash.txt` |
| OpenSSL | 3.0.16 | Apache-2.0 | Windows | `openssl-3.0.16.txt` |
| Tcl/Tk | 8.6.15 | TCL | Windows | `tcl-tk-8.6.15.txt` |
| zlib | 1.3.1 | Zlib | Windows | `zlib-1.3.1.txt` |
| liblzma (XZ Utils) | 5.2.5 | 퍼블릭 도메인 | Windows | `xz-5.2.5.txt` |
| NumPy · OpenBLAS | 2.5.5 | BSD-3-Clause 외 | Windows | `numpy-2.5.5.txt` |
| python-sounddevice | 0.5.6 | MIT | Windows | `sounddevice-0.5.6.txt` |
| PortAudio | 19.7.0 | MIT | Windows | `portaudio-19.7.0.txt` |
| CFFI | 2.1.1 | MIT-0 | Windows | `cffi-2.1.1.txt` |
| PyInstaller | 6.22.3 | GPL-2.0-or-later(부트로더 예외), Apache-2.0 | Windows | `pyinstaller-6.22.3.txt` |
| Microsoft Visual C++ · Universal C Runtime | 14.x, 10.0.26100 | Microsoft 배포 조건 | Windows | 아래 설명 |
| Cohere Transcribe 2 Nano | GGUF 변환본 | Apache-2.0 | 첫 실행 때 받음 | 아래 설명 |
| Whisper small | `ggml-small.bin` | MIT | 필요할 때 받음 | `openai-whisper.txt` |

# 앱 안에 든 것

## whisper.cpp
- 저작권: Copyright (c) 2023-2024 The ggml authors
- 라이선스: MIT — `licenses/whisper.cpp.txt`
- 출처: https://github.com/ggml-org/whisper.cpp
- 판: Mac은 태그 `v1.7.5`(실제 커밋은 앱 `Contents/Resources/whisper-commit.txt`), Windows는 태그 `v1.7.6`
- 넣는 파일: `whisper-cli`, `ipta-transcriber`(입타가 쓴 `Native/transcriber.cpp`에 whisper.cpp를 이어 붙임), Windows의 `whisper.dll`, `ggml*.dll`
- 함께 들어 있는 코드 — `licenses/whisper.cpp-vendor.txt`
  - miniaudio 0.11.22: Copyright 2025 David Reid, 퍼블릭 도메인 또는 MIT-0
  - stb_vorbis: Copyright (c) 2017 Sean Barrett, MIT 또는 퍼블릭 도메인
  - JSON for Modern C++ 3.11.2: Copyright (c) 2013-2022 Niels Lohmann, MIT
  - llamafile sgemm: Copyright 2024 Mozilla Foundation, MIT
  - YaRN: Copyright (c) 2023 Jeffrey Quesnelle and Bowen Peng, MIT

## ggml
- whisper.cpp와 llama.cpp에 포함됩니다. 저작권과 라이선스(MIT)는 두 프로젝트와 같습니다.

## llama.cpp
- 저작권: Copyright (c) 2023-2026 The ggml authors
- 라이선스: MIT — `licenses/llama.cpp-b13355.txt`
- 출처: https://github.com/ggml-org/llama.cpp
- 빌드 시 핀된 태그: `b13355` (실제 커밋은 앱 `Contents/Resources/llama-commit.txt`)
- Mac 앱 Helpers에 `llama-server`를 arch별로 빌드해 넣습니다. 웹 화면과 OpenSSL은 끄고 빌드합니다.
- Windows 빌드에 넣는 판: release `b13355` (`llama-b13355-bin-win-cpu-x64.zip`)
- 고정 URL: `https://github.com/ggml-org/llama.cpp/releases/download/b13355/llama-b13355-bin-win-cpu-x64.zip`
- SHA-256: `63ccde3d7ab97c0d8e9dfcead4d800dfe32d4fdd23c761b6d66bf1f04f44ad7d`
- 크기: 27,350,080 bytes
- 넣는 곳: `windows/Helpers/llama/` (`llama-server.exe`와 실행에 필요한 DLL). whisper.cpp의 `ggml*.dll`과 폴더를 나눠 섞지 않습니다.
- 함께 들어 있는 코드 — `licenses/llama.cpp-b13355-vendor.txt`
  - cpp-httplib: Copyright (c) 2017 yhirose, MIT
  - JSON for Modern C++: Copyright (c) 2013-2025 Niels Lohmann, MIT
  - Wuffs: Copyright 2023 The Wuffs Authors, MIT 또는 Apache-2.0
  - miniaudio 0.11.26: Copyright 2026 David Reid, 퍼블릭 도메인 또는 MIT-0
  - xxHash: Copyright (c) 2012-2021 Yann Collet, BSD-2-Clause
  - rotate-bits: Copyright (c) 2021 William Casarin, MIT
  - llamafile sgemm: Copyright 2024 Mozilla Foundation, MIT
  - YaRN: Copyright (c) 2023 Jeffrey Quesnelle and Bowen Peng, MIT
  - SHA-1(Steve Reid), SHA-256(Igor Pavlov), subprocess.h, base64.hpp: 퍼블릭 도메인

## Llama Chat 웹 화면 (Windows)
- llama.cpp가 배포하는 Windows용 `llama-server-impl.dll` 안에 웹 채팅 화면이 들어 있습니다. 입타는 이 화면을 열지 않습니다. Mac 앱에는 없습니다.
- 라이선스: Llama Chat은 MIT(Copyright (c) ggml). 화면을 만드는 데 쓰는 npm 꾸러미는 MIT, ISC, BSD-2-Clause, BSD-3-Clause, Apache-2.0입니다. DOMPurify는 MPL-2.0과 Apache-2.0 가운데 Apache-2.0을 고릅니다.
- 글 전체: `licenses/llama.cpp-b13355-webui.txt`. 잠금 파일(`ui/apps/chat/package-lock.json`)로 찾은 꾸러미와 그 의존 꾸러미를 모두 적어, 실제로 든 것보다 넓습니다.
- Llama 상표 그림의 출처: https://www.npmjs.com/package/@ggml-org/llama-brand (판 0.1.0, ggml-org). 그림은 CC BY-NC 4.0이고, ggml-org가 `BRAND-USAGE.md`에서 llama.cpp를 가리키는 용도의 재배포를 상업적 배포까지 따로 허락합니다. 입타는 이 그림을 고치거나 입타의 상표로 쓰지 않습니다. 입타는 ggml-org와 제휴하거나 보증받은 제품이 아닙니다.
- Llama Sans, Llama Mono 글꼴: SIL Open Font License 1.1

## BoringSSL (Windows)
- 라이선스: Apache-2.0 — `licenses/boringssl-0.20261208.0.txt`
- 출처: https://boringssl.googlesource.com/boringssl (태그 `0.20261208.0`)
- llama.cpp가 배포하는 `llama-common.dll`, `llama-server-impl.dll` 안에 들어 있습니다.

## LLVM OpenMP runtime (`libomp.dll`)
- 라이선스: Apache 2.0 with LLVM Exceptions — `licenses/llvm-openmp-22.1.8.txt`
- 출처: https://github.com/llvm/llvm-project (22.1.8). llama.cpp Windows CPU 빌드 `b13355`에 포함된 `libomp.dll`과 `LICENSE-LLVM-OpenMP`
- `Helpers/llama/`에 함께 넣습니다.

## Windows 말소리 판별: Silero VAD
- 저작권: Copyright (c) 2020-present Silero Team
- 라이선스: MIT — `licenses/silero-vad-5.1.2.txt` (https://github.com/snakers4/silero-vad)
- 변환본: https://huggingface.co/ggml-org/whisper-vad
- 모델: `ggml-silero-v5.1.2.bin`, revision `9ffd54a1e1ee413ddf265af9913beaf518d1639b`
- SHA-256: `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf`
- EXE에 포함하며 이 컴퓨터에서만 사용합니다. 녹음·받아쓰기 모델·AI 계정 설정은 바꾸지 않습니다.

## Python (Windows)
- 저작권: Copyright (c) 2001-2023 Python Software Foundation; All Rights Reserved
- 라이선스: PSF License Version 2 — `licenses/python-3.12.10.txt`
- 출처: https://www.python.org/downloads/release/python-31210/
- Python 안에 든 다른 코드(Expat, libmpdec, Mersenne Twister 등): `licenses/python-3.12.10-incorporated.rst`
- 해시 함수 HACL*(Copyright (c) 2016-2022 INRIA, CMU and Microsoft Corporation, MIT), BLAKE2(CC0): `licenses/python-3.12.10-hash.txt`
- Python이 함께 쓰는 라이브러리
  - bzip2 1.0.8: Copyright (C) 1996-2019 Julian R Seward — `licenses/python-3.12.10.txt`
  - libffi 3.4.4(`libffi-8.dll`): Copyright (c) 1996-2022 Anthony Green, Red Hat, Inc and others, MIT — `licenses/python-3.12.10.txt`
  - liblzma 5.2.5(XZ Utils): 퍼블릭 도메인 — `licenses/xz-5.2.5.txt`

## OpenSSL (Windows)
- 저작권: Copyright 1998-2025 The OpenSSL Authors. All rights reserved.
- 라이선스: Apache-2.0 — `licenses/openssl-3.0.16.txt`
- 출처: https://github.com/openssl/openssl (태그 `openssl-3.0.16`)
- 넣는 파일: `libcrypto-3.dll`, `libssl-3.dll`

## Tcl/Tk (Windows)
- 저작권: Regents of the University of California, Sun Microsystems, Inc., Scriptics Corporation, ActiveState Corporation and other parties
- 라이선스: TCL — `licenses/tcl-tk-8.6.15.txt`
- 출처: https://github.com/tcltk/tcl, https://github.com/tcltk/tk (태그 `core-8-6-15`)
- 넣는 파일: `tcl86t.dll`, `tk86t.dll`, `_tcl_data/`, `_tk_data/`, `tcl8/`

## zlib (Windows)
- 저작권: (C) 1995-2022 Jean-loup Gailly and Mark Adler
- 라이선스: Zlib — `licenses/zlib-1.3.1.txt`
- 출처: https://github.com/madler/zlib (태그 `v1.3.1`)
- 넣는 파일: `zlib1.dll`. Python과 PyInstaller 실행부에도 들어 있습니다.

## NumPy (Windows)
- 저작권: Copyright (c) 2005-2025, NumPy Developers.
- 라이선스: BSD-3-Clause — `licenses/numpy-2.5.5.txt`
- 출처: https://github.com/numpy/numpy (2.5.5, PyPI 배포본)
- 함께 든 OpenBLAS(BSD-3-Clause), LAPACK(BSD-3-Clause-Open-MPI), GCC runtime(GPL-3.0-or-later WITH GCC-exception-3.1)의 글도 같은 파일에 있습니다. GCC runtime은 예외 조항에 따라 입타 소스에 GPL을 요구하지 않습니다.

## python-sounddevice (Windows)
- 저작권: Copyright (c) 2015-2025 Matthias Geier
- 라이선스: MIT — `licenses/sounddevice-0.5.6.txt`
- 출처: https://github.com/spatialaudio/python-sounddevice (0.5.6)

## PortAudio (Windows)
- 저작권: Copyright (c) 1999-2006 Ross Bencina and Phil Burk
- 라이선스: MIT — `licenses/portaudio-19.7.0.txt`
- 출처: https://github.com/PortAudio/portaudio (v19.7.0), 빌드본 https://github.com/spatialaudio/portaudio-binaries
- `libportaudio64bit.dll`만 넣습니다. Steinberg ASIO SDK가 든 `*-asio.dll`은 넣지 않습니다.

## CFFI (Windows)
- 라이선스: MIT-0 — `licenses/cffi-2.1.1.txt`
- 출처: https://github.com/python-cffi/cffi (2.1.1)

## PyInstaller (Windows)
- 저작권: Copyright (c) 2010-2023, PyInstaller Development Team; Copyright (c) 2005-2009, Giovanni Bajo; Based on previous work under copyright (c) 2002 McMillan Enterprises, Inc.
- 라이선스: 부트로더는 GPL-2.0-or-later에 배포 예외, 실행 훅은 Apache-2.0 — `licenses/pyinstaller-6.22.3.txt`
- 출처: https://github.com/pyinstaller/pyinstaller (v6.22.3)
- 부트로더 예외에 따라 PyInstaller로 묶은 프로그램은 자기 라이선스로 나눠 줄 수 있습니다.

## Microsoft 실행 파일 (Windows)
- 저작권: © Microsoft Corporation. All rights reserved.
- 넣는 파일: `MSVCP140.dll`, `VCRUNTIME140.dll`, `VCRUNTIME140_1.dll`, `VCOMP140.DLL`, `ucrtbase.dll`, `api-ms-win-*.dll`
- 이 파일들은 오픈소스가 아니며 입타의 MIT 라이선스가 적용되지 않습니다. Microsoft가 프로그램과 함께 나눠 주도록 허락한 파일입니다: https://learn.microsoft.com/en-us/visualstudio/releases/2022/redistribution
- 입타는 이 파일을 고치지 않습니다. 이 파일을 받는 사람도 Microsoft의 저작권·상표 표시를 바꾸거나, Microsoft 운영체제가 아닌 곳에서 쓰도록 나눠 주거나, Microsoft가 입타를 만들거나 보증한 것처럼 나타내면 안 됩니다. 원문은 `licenses/python-3.12.10.txt`의 「Additional Conditions for this Windows binary build」입니다.

## Apple 시스템 프레임워크
AppKit, AVFoundation, Carbon 등은 Apple SDK 라이선스를 따릅니다. 재배포하지 않습니다.

# 앱이 내려받는 것 (설치본에 없음)

## Cohere Transcribe 2 Nano
- 라이선스: Apache 2.0 (https://www.apache.org/licenses/LICENSE-2.0)
- 원 모델: https://huggingface.co/CohereLabs/cohere-transcribe-2.0-nano (Cohere)
- 출처: https://huggingface.co/ggml-org/cohere-transcribe-2.0-nano-GGUF (ggml-org가 GGUF로 바꾼 것)
- revision: `5f9f904d20e6f5184dbf8458400d4782dc272b58`
- 글 부분: `cohere-transcribe-2.0-nano-Q8_0.gguf`
- SHA-256: `27564359d217fecf66bbc587108004176dadd4d0bfd7b7bde99013da72caba03`
- 크기: 89,563,136 bytes
- 소리 부분: `mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf`
- SHA-256: `d62d82cb2613505342c83d78e0fee9d4b63aaad858f7c6d71a899e1e1f94c569`
- 크기: 383,457,888 bytes
- 앱이 첫 실행 때 Hugging Face에서 받아 크기와 SHA-256을 검사합니다. 설치본에는 넣지 않습니다. 기존 whisper `ggml-small.bin`은 새 모델이 없거나 실패할 때의 대체로 남겨 둡니다.
- Mac 저장 위치: `~/Library/Application Support/Malgyeol/Models/cohere-transcribe-2.0-nano-Q8_0.gguf`와 `mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf`

## OpenAI Whisper / ggml-small.bin
- 저작권: Copyright (c) 2022 OpenAI
- 원 가중치: MIT — `licenses/openai-whisper.txt` (https://github.com/openai/whisper)
- 변환본: https://huggingface.co/ggerganov/whisper.cpp (`ggml-small.bin`)
- 고정 URL: `https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin`
- SHA-256: `1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b`
- 크기: 487,601,967 bytes
- 저장 위치: `~/Library/Application Support/Malgyeol/Models/` (앱 번들 홈 경로 하드코딩 없음)
- 새 코히어 모델이 없거나 실패할 때의 대체로 남겨 둡니다. 앱이 이 파일을 지우지 않습니다.

문장 다듬기를 연결하면 고른 회사로 글만 보냅니다. 키는 이용자 본인 것만 쓰며, 이 저장소에 키가 들어 있지 않습니다. 받아 적기 소리는 보내지 않습니다.
