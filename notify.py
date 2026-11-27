#!/usr/bin/env python3
"""유튜브 채널 커뮤니티(게시물) 탭의 새 글과, 유튜버가 자기 글/영상에 단 댓글을 텔레그램으로 보냅니다.

환경변수:
  TELEGRAM_BOT_TOKEN  텔레그램 봇 토큰 (GitHub Secret)
  TELEGRAM_CHAT_ID    알림 받을 채팅 ID (GitHub Secret)
  CHANNEL_HANDLE      채널 핸들 (기본값: us_stock_option)
  CHECK_COMMENTS      "0"이면 댓글 확인 끔 (기본값: 1)
  COMMENT_POSTS       댓글을 확인할 최근 게시물 수 (기본값: 5)
  COMMENT_VIDEOS      댓글을 확인할 최근 영상 수 (기본값: 5)
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

CHANNEL = os.environ.get("CHANNEL_HANDLE", "us_stock_option").lstrip("@")
POSTS_URL = f"https://www.youtube.com/@{CHANNEL}/posts"
SEEN_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen.json")
MAX_SEEN = 200
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")


def fetch_html(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "ko-KR,ko;q=0.9",
        # EU 동의 페이지 우회용 쿠키
        "Cookie": "CONSENT=YES+1; SOCS=CAI",
    })
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def extract_initial_data(html):
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        m = re.search(r'ytInitialData"\]\s*=\s*(\{.*?\});', html, re.S)
    if not m:
        raise RuntimeError("ytInitialData를 찾지 못했습니다 (페이지 구조 변경 가능성)")
    return json.loads(m.group(1))


def runs_text(obj):
    if not obj:
        return ""
    if "simpleText" in obj:
        return obj["simpleText"]
    return "".join(r.get("text", "") for r in obj.get("runs", []))


def find_posts(data):
    """ytInitialData 어디에 있든 backstagePostRenderer를 모두 찾는다 (페이지 순서 = 최신순)."""
    posts = []

    def walk(o):
        if isinstance(o, dict):
            b = o.get("backstagePostRenderer")
            if b and b.get("postId"):
                posts.append(parse_post(b))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)

    walk(data)
    # 중복 제거 (공유 게시물 등에서 중첩될 수 있음)
    uniq, ids = [], set()
    for p in posts:
        if p["id"] not in ids:
            ids.add(p["id"])
            uniq.append(p)
    return uniq


def parse_post(b):
    image = None
    att = b.get("backstageAttachment") or {}
    imgs = []
    if "backstageImageRenderer" in att:
        imgs = [att["backstageImageRenderer"]]
    elif "postMultiImageRenderer" in att:
        imgs = [i.get("backstageImageRenderer", {}) for i in att["postMultiImageRenderer"].get("images", [])]
    for im in imgs:
        thumbs = (im.get("image") or {}).get("thumbnails") or []
        if thumbs:
            image = thumbs[-1]["url"]
            break
    video_id = (att.get("videoRenderer") or {}).get("videoId")
    return {
        "id": b["postId"],
        "text": runs_text(b.get("contentText")),
        "time": runs_text(b.get("publishedTimeText")),
        "author": runs_text(b.get("authorText")),
        "image": image,
        "video": f"https://youtu.be/{video_id}" if video_id else None,
    }


def load_seen():
    try:
        with open(SEEN_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        return None
    if isinstance(data, list):  # 예전 형식 (게시물 ID 목록)
        return {"posts": data}
    return data


def save_seen(seen):
    out = {k: v[:MAX_SEEN] for k, v in seen.items()}
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


def tg(method, payload):
    token = os.environ["TELEGRAM_BOT_TOKEN"]
    data = urllib.parse.urlencode(payload).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=data)
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.load(r)
    if not res.get("ok"):
        raise RuntimeError(f"Telegram 오류: {res}")


def send(post):
    link = f"https://www.youtube.com/post/{post['id']}"
    header = f"📢 {post['author'] or CHANNEL} 새 커뮤니티 글"
    footer = f"\n\n🔗 {link}"
    if post["video"]:
        footer += f"\n🎬 {post['video']}"
    body = post["text"].strip() or "(본문 없음)"
    limit = 4096 - len(header) - len(footer) - 10
    if len(body) > limit:
        body = body[:limit] + "…"
    tg("sendMessage", {
        "chat_id": os.environ["TELEGRAM_CHAT_ID"],
        "text": f"{header}\n\n{body}{footer}",
        "disable_web_page_preview": "false",
    })
    if post["image"]:
        try:
            tg("sendPhoto", {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "photo": post["image"]})
        except Exception as e:  # 이미지 실패는 무시
            print("이미지 전송 실패:", e, file=sys.stderr)


# ---------------------------------------------------------------- 댓글

INNERTUBE_CTX = {"client": {"clientName": "WEB", "clientVersion": "2.20261125.00.00",
                            "hl": "ko", "gl": "KR"}}


def innertube(endpoint, continuation):
    body = json.dumps({"context": INNERTUBE_CTX, "continuation": continuation}).encode()
    req = urllib.request.Request(
        f"https://www.youtube.com/youtubei/v1/{endpoint}?prettyPrint=false",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": UA,
                 "Accept-Language": "ko-KR,ko;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from walk(v)


def first_token(o):
    for d in walk(o):
        cmd = d.get("continuationCommand")
        if isinstance(cmd, dict) and cmd.get("token"):
            return cmd["token"]
    return None


def comment_section_token(data):
    """게시물/영상 페이지에서 댓글 영역을 여는 continuation 토큰."""
    sections = [d["itemSectionRenderer"] for d in walk(data)
                if isinstance(d.get("itemSectionRenderer"), dict)]
    preferred = [s for s in sections if s.get("sectionIdentifier") == "comment-item-section"]
    others = [s for s in sections if s.get("targetId") != "watch-next-feed"
              and s.get("sectionIdentifier") != "comment-item-section"]
    for s in preferred + others:
        for c in s.get("contents", []):
            if "continuationItemRenderer" in c:
                tok = first_token(c)
                if tok:
                    return tok
    return None


def newest_sort_token(resp):
    """댓글 정렬을 '최신순'으로 바꾸는 토큰 (없으면 None)."""
    for d in walk(resp):
        menu = d.get("sortFilterSubMenuRenderer")
        if isinstance(menu, dict):
            items = menu.get("subMenuItems", [])
            if len(items) >= 2:
                return first_token(items[1])
    return None


def comment_entities(resp):
    out = {}
    for d in walk(resp):
        p = d.get("commentEntityPayload")
        if isinstance(p, dict):
            props = p.get("properties", {})
            cid = props.get("commentId")
            if cid:
                out[cid] = {
                    "id": cid,
                    "text": (props.get("content") or {}).get("content", ""),
                    "time": props.get("publishedTime", ""),
                    "channel": (p.get("author") or {}).get("channelId"),
                    "author": (p.get("author") or {}).get("displayName", ""),
                }
    return out


def creator_reply_tokens(resp, max_threads):
    """유튜버가 답글을 단 스레드의 (스레드 ID, 답글 토큰) 목록."""
    marked, all_threads = [], []
    for d in walk(resp):
        th = d.get("commentThreadRenderer")
        if not isinstance(th, dict):
            continue
        rep = (th.get("replies") or {}).get("commentRepliesRenderer")
        if not rep:
            continue
        tid = None
        for x in walk(th.get("commentViewModel") or th.get("comment") or {}):
            if isinstance(x.get("commentId"), str):
                tid = x["commentId"]
                break
        tok = first_token(rep)
        if not tok:
            continue
        all_threads.append((tid, tok))
        if "viewRepliesCreatorThumbnail" in rep:  # 유튜버 답글 표시
            marked.append((tid, tok))
    # 표시가 있으면 그 스레드만, 없으면(구조 변경 대비) 답글 있는 스레드 일부 확인
    return (marked or all_threads)[:max_threads]


def creator_comments_on(page_url, endpoint, channel_id):
    """페이지(게시물 or 영상)의 댓글 중 유튜버 본인이 쓴 것 (답글 포함)."""
    data = extract_initial_data(fetch_html(page_url))
    tok = comment_section_token(data)
    if not tok:
        print(f"  {page_url}: 댓글 영역 토큰 없음")
        return []
    resp = innertube(endpoint, tok)
    sort_tok = newest_sort_token(resp)
    if sort_tok:
        resp = innertube(endpoint, sort_tok)
    ents = comment_entities(resp)
    for tid, rtok in creator_reply_tokens(resp, max_threads=15):
        time.sleep(0.5)
        try:
            rresp = innertube(endpoint, rtok)
        except Exception as e:
            print("답글 불러오기 실패:", e, file=sys.stderr)
            continue
        for c in comment_entities(rresp).values():
            c["parent"] = tid
            ents.setdefault(c["id"], c)
    if os.environ.get("DEBUG_COMMENTS") == "1":
        for c in ents.values():
            print("    DBG", c["channel"], c["author"], "답글" if c.get("parent") else "", c["text"][:30].replace("\n", " "))
        for d in walk(resp):
            p = d.get("commentEntityPayload")
            if isinstance(p, dict):
                print("    DBG author keys:", json.dumps(p.get("author"), ensure_ascii=False)[:400])
                break
    if os.environ.get("DEBUG_COMMENTS") == "1":
        ths = [d["commentThreadRenderer"] for d in walk(resp) if isinstance(d.get("commentThreadRenderer"), dict)]
        withrep = [t for t in ths if t.get("replies")]
        print("    DBG threads", len(ths), "with replies", len(withrep), "thread keys", list(ths[0].keys()) if ths else None)
        if withrep:
            rep = withrep[0]["replies"]
            print("    DBG replies:", json.dumps(rep, ensure_ascii=False)[:1500])
    print(f"  {page_url}: 정렬토큰={'있음' if sort_tok else '없음'}, 댓글 {len(ents)}개 로드")
    mine = []
    for c in ents.values():
        if c["channel"] == channel_id:
            parent = ents.get(c.get("parent"))
            c["parent_text"] = parent["text"] if parent else None
            c["parent_author"] = parent["author"] if parent else None
            mine.append(c)
    return mine


def latest_video_ids(channel_id, n):
    xml = fetch_html(f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}")
    return re.findall(r"<yt:videoId>([^<]+)</yt:videoId>", xml)[:n]


def channel_id_from(html):
    m = re.search(r'"externalId":"(UC[^"]+)"', html) or re.search(r'"channelId":"(UC[^"]+)"', html)
    return m.group(1) if m else None


def send_comment(c, where, link):
    lines = [f"💬 {c['author'] or CHANNEL} 님이 {where}에 댓글을 달았어요"]
    if c.get("parent_text"):
        pt = c["parent_text"].strip().replace("\n", " ")
        lines.append(f"\n↪ {c.get('parent_author') or ''}: {pt[:200]}{'…' if len(pt) > 200 else ''}")
    lines.append("\n" + (c["text"].strip()[:3500] or "(내용 없음)"))
    lines.append(f"\n🔗 {link}")
    tg("sendMessage", {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": "\n".join(lines),
                       "disable_web_page_preview": "true"})


def collect_comments(posts, channel_id):
    """(댓글, 어디에, 링크) 목록. 개별 실패는 건너뜀."""
    found = []
    for p in posts[: int(os.environ.get("COMMENT_POSTS", "5"))]:
        try:
            for c in creator_comments_on(f"https://www.youtube.com/post/{p['id']}", "browse", channel_id):
                snippet = p["text"].strip().split("\n")[0][:30]
                found.append((c, f"게시물 「{snippet}」",
                              f"https://www.youtube.com/post/{p['id']}?lc={c['id']}"))
        except Exception as e:
            print(f"게시물 {p['id']} 댓글 확인 실패:", e, file=sys.stderr)
        time.sleep(1)
    try:
        vids = latest_video_ids(channel_id, int(os.environ.get("COMMENT_VIDEOS", "5")))
    except Exception as e:
        print("영상 목록 실패:", e, file=sys.stderr)
        vids = []
    for v in vids:
        try:
            for c in creator_comments_on(f"https://www.youtube.com/watch?v={v}", "next", channel_id):
                found.append((c, "영상", f"https://www.youtube.com/watch?v={v}&lc={c['id']}"))
        except Exception as e:
            print(f"영상 {v} 댓글 확인 실패:", e, file=sys.stderr)
        time.sleep(1)
    return found


# ---------------------------------------------------------------- 실행

def main():
    if os.environ.get("TEST_TELEGRAM") == "1":
        tg("sendMessage", {"chat_id": os.environ["TELEGRAM_CHAT_ID"],
                           "text": f"✅ 테스트: @{CHANNEL} 알림 봇 연결이 정상입니다."})
        print("텔레그램 테스트 메시지 전송 완료")
    html = fetch_html(POSTS_URL)
    posts = find_posts(extract_initial_data(html))
    if not posts:
        raise RuntimeError("게시물을 하나도 찾지 못했습니다")
    seen = load_seen() or {}

    # 새 게시물
    if "posts" not in seen:
        seen["posts"] = [p["id"] for p in posts]
        print(f"첫 실행: 기존 글 {len(posts)}개를 기록만 했습니다.")
    else:
        new = [p for p in posts if p["id"] not in seen["posts"]]
        for p in reversed(new):  # 오래된 것부터 전송
            send(p)
            seen["posts"].insert(0, p["id"])
            print("글 전송:", p["id"], p["text"][:40].replace("\n", " "))
        print(f"게시물 {len(posts)}개 확인, 새 글 {len(new)}개")
    save_seen(seen)

    # 유튜버 댓글
    if os.environ.get("CHECK_COMMENTS", "1") == "0":
        return
    channel_id = channel_id_from(html)
    if not channel_id:
        print("채널 ID를 찾지 못해 댓글 확인을 건너뜁니다", file=sys.stderr)
        return
    found = collect_comments(posts, channel_id)
    if "comments" not in seen:
        seen["comments"] = [c["id"] for c, _, _ in found]
        print(f"첫 실행: 기존 유튜버 댓글 {len(found)}개를 기록만 했습니다.")
    else:
        sent = 0
        for c, where, link in found:
            if c["id"] in seen["comments"]:
                continue
            send_comment(c, where, link)
            seen["comments"].insert(0, c["id"])
            sent += 1
        print(f"유튜버 댓글 {len(found)}개 확인, 새 댓글 {sent}개 전송")
    save_seen(seen)


if __name__ == "__main__":
    main()
