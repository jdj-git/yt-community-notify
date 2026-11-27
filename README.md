# 유튜브 커뮤니티 글 → 텔레그램 알림

`@us_stock_option`(미국주식.선물.옵션) 채널의 게시물 탭을 10분마다 확인해서 새 글이 올라오면 텔레그램 봇으로 본문, 링크, 첨부 이미지를 보냅니다.
또 유튜버 본인이 최근 게시물 5개와 최근 영상 5개의 댓글란에 단 댓글·답글도 알려줍니다 (답글이면 어떤 댓글에 대한 답인지 함께 표시).

## 설정
1. 이 폴더를 GitHub 저장소로 올립니다 (Public 권장: Actions 무료 무제한).
2. 저장소 Settings → Secrets and variables → Actions → New repository secret
   - `TELEGRAM_BOT_TOKEN`: BotFather에서 받은 토큰
   - `TELEGRAM_CHAT_ID`: 알림 받을 채팅 ID (봇에게 아무 메시지나 보낸 뒤 `https://api.telegram.org/bot<토큰>/getUpdates` 에서 `chat.id` 확인)
3. Actions 탭 → community-post-notify → Run workflow 로 한 번 실행.
   첫 실행은 기존 글을 기록만 하고, 다음 실행부터 새 글만 알립니다.

## 참고
- 댓글 확인 범위는 워크플로의 환경변수 `COMMENT_POSTS`, `COMMENT_VIDEOS`로 바꿀 수 있고, `CHECK_COMMENTS: "0"`이면 댓글 알림을 끕니다.
- 다른 채널에 단 댓글은 유튜브가 모아 보여주는 곳이 없어 알 수 없습니다.
- 유튜브 공식 API는 커뮤니티 글을 제공하지 않아서 게시물 페이지의 `ytInitialData`를 읽습니다. 유튜브가 구조를 바꾸면 실패할 수 있고, 그때는 Actions 실패 메일이 옵니다.
- 저장소에 60일간 커밋이 없으면 GitHub가 예약 실행을 멈춥니다. 새 글이 올라올 때마다 `seen.json`이 커밋되므로 보통은 문제없지만, 멈추면 Actions 탭에서 다시 켜면 됩니다.
