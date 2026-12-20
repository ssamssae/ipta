# 입타 윈도우

Windows 10/11 x64용 한국어 받아 적기 앱입니다. 받아 적기는 이 컴퓨터에서 처리합니다.

## 설치와 사용
1. [GitHub Releases](https://github.com/ssamssae/ipta/releases)에서 `Ipta-VERSION-windows.exe`를 받습니다. Python이나 whisper를 따로 설치하지 않습니다.
2. 아래 **실행 차단 안내**를 확인한 뒤 EXE를 실행합니다. 첫 실행 안내에서 **확인 · 시작하기**를 누르고 **지금 받기**로 모델을 받습니다.
3. 마이크를 고르고 **Alt+D**로 최대 10분 녹음을 시작/정지합니다. **Alt+Shift+C**로 취소합니다.
4. 결과는 쓰던 입력칸에 붙여 넣습니다. 입력되지 않으면 창의 **복사**를 사용하세요.
5. 다듬기는 선택입니다. LM Studio 로컬 모델, 또는 그록·커서·클로드·코덱스 CLI를 설치하고 본인 계정으로 로그인해 사용합니다. 요금과 이용 한도는 연결한 계정을 따릅니다.

WSL에 해당 CLI가 있으면 그곳의 로그인 계정을 우선 사용합니다. Cursor 데스크톱 앱과 `agent` CLI는 별개입니다. WSL에 CLI가 없으면 Windows 설치본을 찾습니다.

Windows EXE는 코드 서명되지 않았습니다. GitHub 배포 파일의 SHA-256을 확인할 수 있습니다. Mac 전용 기본 다듬기는 Windows에 없습니다.

## 업데이트 받기

앱에는 자동 업데이트 기능이 없습니다. [GitHub Releases](https://github.com/ssamssae/ipta/releases)에서 새 Windows EXE와 같은 버전의 SHA-256 파일을 받으세요. 파일을 확인한 뒤 입타를 종료하고 기존 EXE를 새 EXE로 교체합니다. 설정과 받아 적기 모델은 `%APPDATA%\\Ipta`에 남습니다.

Gumroad 시작 패키지 구매자는 구매 영수증의 **View content** 또는 [Gumroad 라이브러리](https://gumroad.com/library)에서 같은 상품에 게시된 업데이트 파일을 추가 결제 없이 받을 수 있습니다. 구매할 때 사용한 이메일로 접근하세요. 패키지의 변경 내역에서 Mac과 Windows 버전을 각각 확인하세요.

### Windows 0.1.32

받아쓰기 모델을 코히어 Transcribe 2 Nano로 바꿨습니다. 처음 실행할 때 새 모델(약 470MB)을 내려받습니다. 같은 자료 비교에서 오류율이 위스퍼 small 10.23%에서 7.25%로 줄었고, 한 건 시간은 5.85초에서 1.05초로 짧아졌습니다(2026-12-16 내부 비교). 기존 `ggml-small.bin`은 지우지 않습니다. 새 모델이 없거나 켜지지 않거나 그 답이 오류면 그 한 번은 기존 모델로 받아 적습니다.

### Windows 0.1.30

그록 다듬기가 받아쓴 요청을 실행 명령으로 해석하던 오류를 수정했습니다. “두 번째 요리” 같은 짧은 글과 “설정을 확인해 줘” 같은 문장을 편집할 원문으로 전달합니다. 다듬기에서는 파일·폴더 조회 도구를 제공하지 않습니다. 내용 보존 검사에 걸린 응답은 받아 적은 글을 유지했다고 안내합니다. 기존 무음 처리 수정도 포함합니다.

### Windows 0.1.29

녹음에 음성 구간이 없으면 받아쓰기와 붙여넣기를 건너뜁니다. 실제로 말한 “감사합니다”나 “네”는 문구만으로 삭제하지 않습니다. 음성 판별 파일은 EXE에 포함되므로 별도 다운로드가 필요하지 않습니다.

## 실행 차단 안내 (SmartScreen / 미서명)

Windows 10/11 **x64**용이며 코드 서명이 없습니다. 실행 전에는 [별도 시작 안내](Windows-start-guide.html)를 읽을 수 있습니다. 빌드 산출물에도 `Windows-start-guide.html`이 EXE와 함께 들어갑니다. 앱이 이미 차단된 상태에서는 앱 안의 안내 창을 띄울 수 없습니다.

1. 공식 `ssamssae/ipta` Releases에서 EXE와 **같은 버전**의 `.exe.sha256`을 받습니다.
2. PowerShell에서 `Get-FileHash .\Ipta-VERSION-windows.exe -Algorithm SHA256`을 실행해 배포 해시와 비교합니다. `VERSION`은 받은 버전으로 바꿉니다. 다르면 실행하지 말고 다시 받으세요. 해시는 파일 일치를 확인하며 서명·안전성 보증을 대신하지 않습니다.
3. **Windows의 PC 보호**가 뜨면 출처를 확인하고 신뢰하는 경우에만 **추가 정보 → 실행**을 선택합니다.
4. 실행 버튼이 없거나 Windows 11 Smart App Control·조직 정책이 차단하면 관리자에게 문의하세요. 보안 기능을 끄거나 앱이 차단을 자동 해제하는 방식은 제공하지 않습니다.

[Microsoft의 SmartScreen 설명](https://learn.microsoft.com/en-us/windows/apps/package-and-deploy/smartscreen-reputation) · [Smart App Control 설명](https://support.microsoft.com/en-us/windows/security/threat-malware-protection/smart-app-control-frequently-asked-questions)

첫 실행 안내는 확인 버튼을 누르면 저장되며, 메인 창의 **시작 안내**에서 다시 열 수 있습니다.

## 모델 다운로드와 오프라인 사용

- 처음 한 번 인터넷 연결과 약 **451 MiB**(473,021,024바이트, 약 473 MB)의 여유 공간이 필요합니다. 모델은 글 부분과 소리 부분 두 파일입니다. 받는 동안 임시 파일을 함께 저장할 공간도 필요합니다.
- **지금 받기**를 누르면 두 파일의 진행률·받은 용량이 표시됩니다. **100%** 이후 SHA-256 무결성 확인이 끝나야 새 모델이 준비됩니다.
- 연결 실패·시간 초과·저장 실패 시 **다시 받기**가 표시됩니다. 인터넷·저장 공간·폴더 권한을 확인하고 재시도하세요. 이어받기 없이 처음부터 받으며, 실패한 파일을 준비 완료로 쓰지 않습니다.
- 새 모델도 없고 기존 `ggml-small.bin`도 없으면 다운로드 중에는 녹음을 시작하지 않습니다. 기존 `ggml-small.bin`이 있으면 새 모델을 받는 동안에도 그 모델로 받아 적습니다. 연결 응답 대기는 최대 30초이며, 다운로드 전체 시간은 연결 속도에 따라 달라집니다.
- 새 모델은 `%APPDATA%\Ipta\Models\cohere-transcribe-2.0-nano-Q8_0.gguf`와 `%APPDATA%\Ipta\Models\mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf`에 저장됩니다. 기존 `ggml-small.bin`은 지우지 않습니다. 새 모델이 없거나 켜지지 않거나 그 답이 오류면 그 한 번은 기존 모델로 받아 적습니다. 준비된 모델로는 **오프라인 받아 적기**가 가능하며, 둘 다 없으면 오프라인에서 시작할 수 없습니다. 온라인 제공자의 다듬기에는 별도 인터넷 연결이 필요합니다.
- 30초를 넘는 녹음은 30초 이하 조각으로 나눠 순서대로 받아 적습니다. 조각 끝의 조용한 지점에서 자르고, 무음 조각은 보내지 않습니다.

## 데이터와 제거
설정·모델·로그는 `%APPDATA%\Ipta`에 저장합니다. EXE를 지우면 앱이 제거됩니다. 저장 데이터는 별도로 남습니다. 다듬기를 연결할 때만 글을 선택한 제공자로 보냅니다.

## 개발과 빌드
Python 3.12 환경에서 `pip install -r requirements-windows.txt`, `python -m ipta_win`으로 실행합니다. `Helpers`에 whisper.cpp의 `whisper-cli.exe`와 DLL을 두고, `Helpers/llama`에 llama.cpp `llama-server.exe`와 그 실행에 필요한 DLL을 둡니다. 두 폴더의 `ggml*.dll`은 섞지 않습니다.

`powershell -File scripts/build_windows.ps1`은 EXE를 만들고 패키지 자체 검사를 실행합니다. GitHub Actions도 같은 스크립트로 빌드합니다. 논리 검사는 `bash windows/scripts/test_windows.sh`로 실행합니다.

WSL 실제 계정의 그록·코덱스·커서 응답을 확인했습니다. 모든 앱/입력칸의 음성 입력 호환성이 검증된 것은 아닙니다. 클로드 실측은 유료 계정 부재로 제외했습니다.

## Windows 0.1.25 통합 개선 (배포 준비)

- 음성 인식 엔진을 미리 준비하고 재사용합니다. 90초간 사용하지 않으면 해제하며, 워커가 실패하면 기존 CLI 방식으로 재시도합니다.
- Grok은 완료된 성공 응답만 사용하고 프로세스 정리를 기다리지 않고 반환합니다. 부분 출력·실패·잘린 결과는 입력하지 않습니다.
- 설정의 **개인 사전·앱별 말투·기록·음성 편집**에서 개인화합니다. 사전은 최대 200개이며, 다듬기를 꺼도 적용됩니다. 앱별 말투는 `cursor.exe` 같은 실행 파일명 기준이며 AI 다듬기 연결이 필요합니다.
- 기록은 기본 꺼짐입니다. 켜면 이 PC에 원문·결과를 최근 50개 저장하고, 끄면 기록을 삭제합니다. 검색 후 결과 복구는 자동으로 입력하지 않습니다.
- **선택한 글 음성 편집 사용**은 기본 꺼짐입니다. 켠 뒤 지원되는 입력칸에서 글을 선택하고 녹음 단축키로 “존댓말로”, “절반으로 줄여”, “영어로 바꿔”라고 말합니다. 선택한 글이 AI 제공자에게 전달됩니다. Windows UI Automation이 선택을 제공하지 않는 입력칸·비밀번호 필드에서는 동작하지 않습니다. 입력칸·선택 범위·앞부분 내용이 달라졌으면 자동 입력하지 않고 결과에 남깁니다.
- 개인화 데이터는 `%APPDATA%\Ipta\Personalization\personalization.json`에 저장합니다. 손상된 파일은 덮어쓰지 않습니다. 마이크 음성은 기록 기능에 저장하지 않습니다.

맥 #8의 SwiftUI GroupBox 변경은 Windows Tk에 직접 적용할 대상이 없습니다. 대신 첫 실행·설정·개인화 화면의 실제 Tk 위젯 스모크를 Windows CI에서 검사합니다.
