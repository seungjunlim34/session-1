# 점수판 (강사용)

EC2 한 대에서 실행하는 퀴즈 제출 및 자동 채점 서비스입니다. git에 올라가지 않습니다.

## 실행

```bash
pip install -r requirements.txt
ADMIN_TOKEN=<임의의 문자열> uvicorn app:app --host 0.0.0.0 --port 8000
```

- 제출 페이지: `http://<EC2 IP>:8000/`
- 점수판: `http://<EC2 IP>:8000/board`
- 보안그룹에서 8000 포트를 교육장 IP에만 여세요.

## 사전 준비

1. `users.csv`에 참가자 코드, 이름, 그룹(`console` 또는 `ai`)을 채웁니다. 학생은 코드로만 입장하고 그룹은 고를 수 없습니다.
2. `answers.toml`의 `TODO` 값을 환경 구성 후 실제 값으로 바꿉니다. 정답은 서버에만 있고 화면에 나오지 않습니다.
3. `config.toml`에서 구간 점수, 가중치, 파트 이름을 조정합니다. 저장하면 다음 요청부터 반영되고, 이미 제출된 정답의 점수도 새 값으로 다시 계산됩니다.

## 점수 규칙

- 정답을 낸 순서(서버 시각)로만 등수를 매깁니다. 오답은 순위와 점수에 영향이 없습니다.
- 한 사람은 한 문항에서 한 번만 점수를 받습니다.
- 기본 구간: 1~5등 2점, 6~15등 1점, 이후 0.5점. 순위는 그룹 구분 없이 전체 기준입니다.

## 수동 채점 (Q10)

`type = "manual"` 문항은 제출 후 대기 상태가 됩니다.

```bash
# 대기 목록
curl -H "X-Admin-Token: $ADMIN_TOKEN" http://localhost:8000/api/admin/pending
# 승인 (제출 시각 기준으로 순위 반영)
curl -X POST -H "X-Admin-Token: $ADMIN_TOKEN" -H "Content-Type: application/json" \
  -d '{"id":1,"approve":true}' http://localhost:8000/api/admin/decide
```

## 초기화

리허설 후 기록을 지웁니다.

```bash
curl -X POST -H "X-Admin-Token: $ADMIN_TOKEN" http://localhost:8000/api/admin/reset
```