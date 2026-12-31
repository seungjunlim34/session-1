# Access Key 그룹 설정 안내

강사가 나눠 준 ReadOnly Access Key를 설정합니다.

## 1. 환경변수 설정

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

## 2. 확인

```bash
aws sts get-caller-identity
```

계정 ID와 사용자 이름이 나오면 성공입니다.

## 3. 주의

- 키를 GitHub, 채팅, 스크린샷에 올리지 마세요.
- AI 도구에는 환경변수로만 키를 전달하세요. 프롬프트에 직접 붙여 넣지 마세요.
- 권한은 읽기 전용입니다. 변경 시도는 거부됩니다.
- 실습이 끝나면 키는 강사가 비활성화합니다.

## 4. 리전 목록 조회

```bash
aws ec2 describe-regions --query "Regions[].RegionName" --output text
```