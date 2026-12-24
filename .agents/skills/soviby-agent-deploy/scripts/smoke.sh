#!/bin/bash
# soviby-agent-py 部署冒烟：29 项，幂等可重跑（重复注册按「已存在」通过）。
# 用法：BASE=http://<NAS内网IP>:3110 bash smoke.sh（真实地址见 docs/local-endpoints.md，不入库）
# 无敏感信息：地址由 BASE 传入（脚本不内置任何地址），仅一次性测试账号（docker-smoke / smoke-admin）。
BASE=${BASE:?用法: BASE=http://<NAS内网IP>:3110 bash smoke.sh}
PASS=0; FAIL=0
ck() {
  if [ "$2" = "$3" ]; then PASS=$((PASS+1)); echo "PASS  $1"
  else FAIL=$((FAIL+1)); echo "FAIL  $1 | expect=[$2] got=[$3]"; fi
}
ckc() {
  case "$3" in *"$2"*) PASS=$((PASS+1)); echo "PASS  $1";;
  *) FAIL=$((FAIL+1)); echo "FAIL  $1 | missing=[$2]";; esac
}
code() { curl -s -o /dev/null -w '%{http_code}' "$@"; }
# 幂等注册：201 新建，或 400+REGISTER_USER_ALREADY_EXISTS 视为通过
reg_ok() { # reg_ok <email> <password>
  local out c body
  out=$(curl -s -w '\n%{http_code}' -X POST "$BASE/auth/register" -H 'Content-Type: application/json' \
    -d "{\"email\":\"$1\",\"password\":\"$2\"}")
  c=$(printf '%s' "$out" | tail -1); body=$(printf '%s' "$out" | sed '$d')
  [ "$c" = "201" ] || { [ "$c" = "400" ] && printf '%s' "$body" | grep -q 'REGISTER_USER_ALREADY_EXISTS'; }
}
token() { # token <email> <password> -> access_token 或空
  curl -s -X POST "$BASE/auth/jwt/login" -d "username=$1&password=$2" \
    | grep -o '"access_token":"[^"]*"' | sed 's/.*:"//;s/"//'
}

# ---- 静态文件与公开接口 ----
ck "首页 index.html 200" 200 "$(code "$BASE/")"
for f in css/app.css js/api.js js/sse.js js/state.js js/ui.js; do
  ck "静态 $f 200" 200 "$(code "$BASE/$f")"
done
INFO=$(curl -s "$BASE/app/info")
ckc "/app/info 200 且含 name 字段" '"name"' "$INFO"
echo "      （/app/info 返回：$INFO）"

# ---- 注册与登录正反路径 ----
reg_ok "docker-smoke@gmail.com" "docker-smoke-123" && { PASS=$((PASS+1)); echo "PASS  注册 member（新建或已存在）"; } \
  || { FAIL=$((FAIL+1)); echo "FAIL  注册 member"; }
DUP=$(curl -s -X POST "$BASE/auth/register" -H 'Content-Type: application/json' \
  -d '{"email":"docker-smoke@gmail.com","password":"docker-smoke-123"}')
ck  "重复注册 400" 400 "$(code -X POST "$BASE/auth/register" -H 'Content-Type: application/json' -d '{"email":"docker-smoke@gmail.com","password":"docker-smoke-123"}')"
ckc "重复注册错误码" 'REGISTER_USER_ALREADY_EXISTS' "$DUP"
ck  "短密码 400" 400 "$(code -X POST "$BASE/auth/register" -H 'Content-Type: application/json' \
  -d '{"email":"short-pw@gmail.com","password":"123"}')"
ck  "错密码登录 400" 400 "$(code -X POST "$BASE/auth/jwt/login" \
  -d 'username=docker-smoke@gmail.com&password=wrong-pass')"
ck  "无token /chats 401" 401 "$(code "$BASE/chats")"

TOKEN=$(token "docker-smoke@gmail.com" "docker-smoke-123")
[ -n "$TOKEN" ] && echo "PASS  member 登录取到 token" || { echo "FAIL  member token 为空"; FAIL=$((FAIL+1)); }
reg_ok "smoke-admin@gmail.com" "smoke-admin-123" && { PASS=$((PASS+1)); echo "PASS  注册 admin（新建或已存在）"; } \
  || { FAIL=$((FAIL+1)); echo "FAIL  注册 admin（检查容器 ADMIN_EMAILS 是否含 smoke-admin@gmail.com）"; }
ATOKEN=$(token "smoke-admin@gmail.com" "smoke-admin-123")
[ -n "$ATOKEN" ] && echo "PASS  admin 登录取到 token" || { echo "FAIL  admin token 为空"; FAIL=$((FAIL+1)); }

# ---- 身份与权限三级 ----
ckc "/me/info member" '"role":"member"' "$(curl -s -H "Authorization: Bearer $TOKEN" "$BASE/me/info")"
ckc "/me/info admin"  '"role":"admin"'  "$(curl -s -H "Authorization: Bearer $ATOKEN" "$BASE/me/info")"
ck  "/admin/config 无token 401" 401 "$(code "$BASE/admin/config")"
ck  "/admin/config member 403" 403 "$(code -H "Authorization: Bearer $TOKEN" "$BASE/admin/config")"
ADMIN_CFG=$(curl -s -H "Authorization: Bearer $ATOKEN" "$BASE/admin/config")
ck  "/admin/config admin 200" 200 "$(code -H "Authorization: Bearer $ATOKEN" "$BASE/admin/config")"
ckc "/admin/config 含 assistantName+systemPrompt" 'assistantName' "$ADMIN_CFG"
ckc "/admin/config 含 systemPrompt" 'systemPrompt' "$ADMIN_CFG"

# ---- SSE 对话（真实 LLM 调用，需 .env 里 DEEPSEEK_API_KEY 有效）----
SSE1=$(curl -s -N --max-time 180 -X POST "$BASE/messages" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"text":"用一句话介绍你自己"}')
ckc "SSE 首事件 chat" 'event: chat' "$SSE1"
CHAT_ID=$(printf '%s' "$SSE1" | grep -m1 '"chatId": "' | sed 's/.*"chatId": "\([^"]*\)".*/\1/')
[ -n "$CHAT_ID" ] && echo "PASS  chatId=$CHAT_ID" || { echo "FAIL  未取到 chatId"; FAIL=$((FAIL+1)); }
NTOK=$(printf '%s' "$SSE1" | grep -c '^event: token')
[ "$NTOK" -ge 3 ] && echo "PASS  token 事件 $NTOK 条" || { echo "FAIL  token 事件仅 $NTOK 条"; FAIL=$((FAIL+1)); }
ckc "SSE 收尾 done" 'event: done' "$SSE1"

SSE2=$(curl -s -N --max-time 180 -X POST "$BASE/chats/$CHAT_ID/messages" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"text":"用十个字以内概括你上一句说了什么"}')
ckc "续聊 SSE done（带上下文）" 'event: done' "$SSE2"

# ---- 历史与隔离 ----
HIST=$(curl -s -H "Authorization: Bearer $TOKEN" "$BASE/chats/$CHAT_ID/messages")
NMSG=$(printf '%s' "$HIST" | grep -o '"role"' | wc -l)
# 2026-12-24 起 5 条：新会话首条为欢迎语（kind=intro，随历史接口返回）+ 两轮 user+assistant
ck "历史 5 条（欢迎语+两轮 user+assistant）" 5 "$NMSG"
ck "admin 看别人聊天 403" 403 "$(code -H "Authorization: Bearer $ATOKEN" "$BASE/chats/$CHAT_ID/messages")"
ck "不存在的聊天 404" 404 "$(code -H "Authorization: Bearer $TOKEN" "$BASE/chats/not-exist-id/messages")"
ckc "member 聊天列表含自己的" "$CHAT_ID" "$(curl -s -H "Authorization: Bearer $TOKEN" "$BASE/chats")"
ck  "未知页面 404" 404 "$(code "$BASE/definitely-not-exist")"

echo "----------------------------------------"
echo "SMOKE RESULT: PASS=$PASS FAIL=$FAIL  (chatId=$CHAT_ID)"
[ "$FAIL" -eq 0 ]
