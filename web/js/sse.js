// 发消息这条 SSE 流。
// 浏览器原生 EventSource 只支持 GET、不能带自定义头，而发消息是
// POST + Authorization，所以拿 fetch 的 ReadableStream 自己按空行分块解析。
// 事件序列和服务端（app/routers/chats.py）一致：
//   chat（聊天 id） -> token（增量文本）* N + step（思考过程：调用的技能/MCP/工具）* N
//   -> done（完整文本），失败是 error。
// 这个解析思路和原 TypeScript 客户端的 client.ts 一致。

import { AuthExpiredError } from "./api.js";

function parseSse(block) {
  let event = "message";
  const dataLines = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("event:")) event = line.slice(6).replace(/^ /, "");
    else if (line.startsWith("data:")) dataLines.push(line.slice(5).replace(/^ /, ""));
  }
  if (!dataLines.length) return null;
  try {
    return { event, data: JSON.parse(dataLines.join("\n")) };
  } catch {
    return null;
  }
}

export async function streamChat({ token, text, chatId, onChat, onToken, onStep, onDone, onError }) {
  const path = chatId ? `/chats/${chatId}/messages` : "/messages";
  const resp = await fetch(`${location.origin}${path}`, {
    method: "POST",
    headers: {
      authorization: `Bearer ${token}`,
      "content-type": "application/json",
    },
    body: JSON.stringify({ text }),
  });
  if (!resp.ok || !resp.body) {
    if (resp.status === 401) throw new AuthExpiredError();
    const detail = await resp.text().catch(() => "");
    throw new Error(detail || `请求失败（${resp.status}）`);
  }

  const reader = resp.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let current = chatId;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let split = buf.indexOf("\n\n");
    while (split >= 0) {
      const parsed = parseSse(buf.slice(0, split));
      buf = buf.slice(split + 2);
      if (parsed?.event === "chat" && parsed.data.chatId) {
        current = parsed.data.chatId;
        onChat?.(parsed.data.chatId);
      } else if (parsed?.event === "token" && parsed.data.text) {
        onToken?.(parsed.data.text);
      } else if (parsed?.event === "step") {
        onStep?.(parsed.data); // {type: tool_call|tool_result, kind: skill|mcp|tool, name, target, args|brief, ok}
      } else if (parsed?.event === "done") {
        onDone?.(parsed.data.text ?? "");
      } else if (parsed?.event === "error") {
        onError?.(parsed.data.message ?? "本轮失败");
      }
      split = buf.indexOf("\n\n");
    }
  }
  return current;
}
