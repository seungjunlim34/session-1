# Access Key 설정

PowerShell:

```powershell
$env:AWS_ACCESS_KEY_ID = "<제공받은 키>"
$env:AWS_SECRET_ACCESS_KEY = "<제공받은 시크릿>"
$env:AWS_DEFAULT_REGION = "ap-northeast-2"
```

macOS, Linux:

```bash
export AWS_ACCESS_KEY_ID="<제공받은 키>"
export AWS_SECRET_ACCESS_KEY="<제공받은 시크릿>"
export AWS_DEFAULT_REGION="ap-northeast-2"
```

확인:

```bash
aws sts get-caller-identity
```

## 주의

- 키를 GitHub, 채팅, 스크린샷에 올리지 마세요.
- 권한은 읽기 전용입니다.
- 실습이 끝나면 키는 비활성화됩니다.