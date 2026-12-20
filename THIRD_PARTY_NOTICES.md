# Third-party notices — 입타 (Ipta)

이 앱은 음성을 업로드하지 않습니다.

## whisper.cpp
- 라이선스: MIT
- 출처: https://github.com/ggerganov/whisper.cpp
- 빌드 시 핀된 태그: `v1.7.5` (실제 커밋은 앱 `Contents/Resources/whisper-commit.txt`)

## ggml
- whisper.cpp에 포함. MIT.

## Windows 말소리 판별: Silero VAD
- 라이선스: MIT (https://github.com/snakers4/silero-vad)
- 변환본: https://huggingface.co/ggml-org/whisper-vad
- 모델: `ggml-silero-v5.1.2.bin`, revision `9ffd54a1e1ee413ddf265af9913beaf518d1639b`
- SHA-256: `29940d98d42b91fbd05ce489f3ecf7c72f0a42f027e4875919a28fb4c04ea2cf`
- EXE에 포함하며 이 컴퓨터에서만 사용합니다. 녹음·받아쓰기 모델·AI 계정 설정은 바꾸지 않습니다.

## OpenAI Whisper / ggml-small.bin
- 원 가중치: MIT (https://github.com/openai/whisper)
- 변환본: https://huggingface.co/ggerganov/whisper.cpp (`ggml-small.bin`)
- 고정 URL: `https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin`
- SHA-256: `1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b`
- 크기: 487,601,967 bytes
- 저장 위치: `~/Library/Application Support/Malgyeol/Models/` (앱 번들 홈 경로 하드코딩 없음)
- 새 코히어 모델이 없거나 실패할 때의 대체로 남겨 둡니다. 앱이 이 파일을 지우지 않습니다.

## Apple 시스템 프레임워크
AppKit, AVFoundation, Carbon 등은 Apple SDK 라이선스를 따릅니다. 재배포하지 않습니다.

## llama.cpp
- 라이선스: MIT
- 출처: https://github.com/ggml-org/llama.cpp
- 빌드 시 핀된 태그: `b13355` (실제 커밋은 앱 `Contents/Resources/llama-commit.txt`)
- Mac 앱 Helpers에 `llama-server`를 arch별로 빌드해 넣습니다.
- Windows 빌드에 넣는 판: release `b13355` (`llama-b13355-bin-win-cpu-x64.zip`)
- 고정 URL: `https://github.com/ggml-org/llama.cpp/releases/download/b13355/llama-b13355-bin-win-cpu-x64.zip`
- SHA-256: `63ccde3d7ab97c0d8e9dfcead4d800dfe32d4fdd23c761b6d66bf1f04f44ad7d`
- 크기: 27,350,080 bytes
- 넣는 곳: `windows/Helpers/llama/` (`llama-server.exe`와 실행에 필요한 DLL). whisper.cpp의 `ggml*.dll`과 폴더를 나눠 섞지 않습니다.

## LLVM OpenMP runtime (`libomp.dll`)
- 라이선스: Apache 2.0 with LLVM Exceptions
- 출처: llama.cpp Windows CPU 빌드 `b13355`에 포함된 `libomp.dll`과 `LICENSE-LLVM-OpenMP`
- `Helpers/llama/`에 함께 넣습니다.

## Cohere Transcribe 2 Nano
- 라이선스: Apache 2.0
- 출처: https://huggingface.co/ggml-org/cohere-transcribe-2.0-nano-GGUF
- revision: `5f9f904d20e6f5184dbf8458400d4782dc272b58`
- 글 부분: `cohere-transcribe-2.0-nano-Q8_0.gguf`
- SHA-256: `27564359d217fecf66bbc587108004176dadd4d0bfd7b7bde99013da72caba03`
- 크기: 89,563,136 bytes
- 소리 부분: `mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf`
- SHA-256: `d62d82cb2613505342c83d78e0fee9d4b63aaad858f7c6d71a899e1e1f94c569`
- 크기: 383,457,888 bytes
- 앱이 첫 실행 때 받아 크기와 SHA-256을 검사합니다. 설치본에는 넣지 않습니다. 기존 whisper `ggml-small.bin`은 새 모델이 없거나 실패할 때의 대체로 남겨 둡니다.
- Mac 저장 위치: `~/Library/Application Support/Malgyeol/Models/cohere-transcribe-2.0-nano-Q8_0.gguf`와 `mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf`

문장 다듬기를 연결하면 고른 회사로 글만 보냅니다. 키는 이용자 본인 것만 쓰며, 이 저장소에 키가 들어 있지 않습니다. 받아 적기 소리는 보내지 않습니다.
