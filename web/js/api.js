// 服务端接口封装：注册、登录、聊天列表。
// 页面由服务端自己托管，接口永远同源，直接用 location.origin——
// 手机真机走 http://局域网IP:3000 时 origin 自动就是它，代码里不用改任何地址。

const base = location.origin;

// 带令牌的请求头。后面的新接口统一用它，旧的 getChats/getMe/getMessages 保持原样。
function authHeaders(token) {
  return { authorization: `Bearer ${token}` };
}

const authHints = {
  PASSWORD_TOO_SHORT: "密码太短，至少 8 位",
  PASSWORD_TOO_LONG: "密码太长",
  REGISTER_INVALID_PASSWORD: "密码不满足要求",
  REGISTER_USER_ALREADY_EXISTS: "这个邮箱已经注册过了",
  LOGIN_BAD_CREDENTIALS: "邮箱或密码不对",
};

// token 过期（401）单独成一个错误类型，页面接到它就回登录视图。
export class AuthExpiredError extends Error {
  constructor() {
    super("登录已过期，请重新登录");
  }
}

// 服务端注册/登录的错误 detail 有三种形状：字符串、{ reason }、数组（表单校验）。
// 和原 TypeScript 客户端一样，都翻译成一句人话。
export function authHint(payload) {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) return "登录没有成功";
  const detail = payload.detail;
  // 认识的错误码翻成人话；服务端自己返回的中文文案（注册关闭、访客上限这些）原样透传
  if (typeof detail === "string") return authHints[detail] ?? detail;
  if (detail && typeof detail === "object" && "reason" in detail) {
    const reason = String(detail.reason ?? "");
    if (authHints[reason]) return authHints[reason];
  }
  if (Array.isArray(detail)) return "邮箱格式不对";
  return "登录没有成功";
}

async function throwHttpError(resp) {
  if (resp.status === 401) throw new AuthExpiredError();
  let message = `请求失败（${resp.status}）`;
  const text = await resp.text().catch(() => "");
  if (text) {
    try {
      message = authHint(JSON.parse(text));
    } catch {
      message = text;
    }
  }
  throw new Error(message);
}

export async function registerUser(email, password) {
  const resp = await fetch(`${base}/auth/register`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ email, password }),
  });
  if (!resp.ok) await throwHttpError(resp);
}

export async function loginUser(email, password, rememberMe = false) {
  const resp = await fetch(`${base}/auth/jwt/login`, {
    method: "POST",
    headers: { "content-type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams(
      rememberMe ? { username: email, password, remember_me: "true" } : { username: email, password },
    ),
  });
  if (!resp.ok) await throwHttpError(resp);
  const payload = await resp.json();
  if (!payload.access_token) throw new Error("登录没有成功");
  return payload.access_token;
}

// 助手名字等公开信息，不用登录就能拿（登录页要用）。
export async function getAppInfo() {
  const resp = await fetch(`${base}/app/info`);
  if (!resp.ok) throw new Error(`请求失败（${resp.status}）`);
  return resp.json();
}

// 访客进入：服务端直接建一个访客账号并返回它的令牌（限 1 个会话、5 次对话）。
export async function loginGuest() {
  const resp = await fetch(`${base}/auth/guest`, { method: "POST" });
  if (!resp.ok) await throwHttpError(resp);
  const payload = await resp.json();
  if (!payload.access_token) throw new Error("访客进入没有成功");
  return payload.access_token;
}

// ---------- 管理员：用户管理与系统开关（服务端校验权限，非管理员 403） ----------

async function sendAdminJson(token, path, method, body) {
  const options = { method, headers: { "content-type": "application/json", ...authHeaders(token) } };
  if (method !== "GET") options.body = JSON.stringify(body ?? {}); // GET/HEAD 不能带 body
  const resp = await fetch(`${base}${path}`, options);
  if (!resp.ok) await throwHttpError(resp);
  return resp.json();
}

export async function getAdminUsers(token) {
  const data = await sendAdminJson(token, "/admin/users", "GET");
  return Array.isArray(data.users) ? data.users : [];
}

export function createAdminUser(token, user) {
  return sendAdminJson(token, "/admin/users", "POST", user);
}

export function updateAdminUser(token, userId, patch) {
  return sendAdminJson(token, `/admin/users/${encodeURIComponent(userId)}`, "PATCH", patch);
}

export function deleteAdminUser(token, userId) {
  return sendAdminJson(token, `/admin/users/${encodeURIComponent(userId)}`, "DELETE");
}

export async function getAdminSettings(token) {
  return sendAdminJson(token, "/admin/settings", "GET");
}

export function setAdminSettings(token, patch) {
  return sendAdminJson(token, "/admin/settings", "PUT", patch);
}

// ---------- 管理员：MCP 服务（状态/实时日志/增删改/重载） ----------

export async function getAdminMcp(token) {
  return sendAdminJson(token, "/admin/mcp", "GET");
}

export async function getAdminMcpLogs(token, since) {
  const resp = await fetch(`${base}/admin/mcp/logs?since=${encodeURIComponent(since)}`, {
    headers: { ...authHeaders(token) },
  });
  if (!resp.ok) await throwHttpError(resp);
  return resp.json();
}

export function addAdminMcpServer(token, server) {
  return sendAdminJson(token, "/admin/mcp/servers", "POST", server);
}

export function updateAdminMcpServer(token, name, patch) {
  return sendAdminJson(token, `/admin/mcp/servers/${encodeURIComponent(name)}`, "PATCH", patch);
}

export function deleteAdminMcpServer(token, name) {
  return sendAdminJson(token, `/admin/mcp/servers/${encodeURIComponent(name)}`, "DELETE");
}

export function reloadAdminMcp(token) {
  return sendAdminJson(token, "/admin/mcp/reload", "POST", {});
}

// ---------- 管理员：技能（列表/启停/删除/重载） ----------

export async function getAdminSkills(token) {
  return sendAdminJson(token, "/admin/skills", "GET");
}

export function updateAdminSkill(token, name, patch) {
  return sendAdminJson(token, `/admin/skills/${encodeURIComponent(name)}`, "PATCH", patch);
}

export function deleteAdminSkill(token, name) {
  return sendAdminJson(token, `/admin/skills/${encodeURIComponent(name)}`, "DELETE");
}

export async function reloadAdminSkills(token) {
  return sendAdminJson(token, "/admin/skills/reload", "POST", {});
}

export async function getChats(token) {
  const resp = await fetch(`${base}/chats`, {
    headers: { authorization: `Bearer ${token}` },
  });
  if (!resp.ok) await throwHttpError(resp);
  const data = await resp.json();
  return Array.isArray(data.chats) ? data.chats : [];
}

// 当前登录用户的身份。role: "admin"（管理员名单里的邮箱）/"member"（普通用户）。
export async function getMe(token) {
  const resp = await fetch(`${base}/me/info`, {
    headers: { authorization: `Bearer ${token}` },
  });
  if (!resp.ok) await throwHttpError(resp);
  return resp.json();
}

// 一个聊天的历史消息，重开对话时渲染。
export async function getMessages(token, chatId) {
  const resp = await fetch(`${base}/chats/${encodeURIComponent(chatId)}/messages`, {
    headers: { authorization: `Bearer ${token}` },
  });
  if (!resp.ok) await throwHttpError(resp);
  const data = await resp.json();
  return Array.isArray(data.messages) ? data.messages : [];
}

// 新会话欢迎语：自我介绍 + 可用能力清单（服务端按运行时状态组装，与落库的是同一份）。
// 「新聊天」空屏先渲染它；会话真正创建时服务端把同一份内容落库为第一条消息。
export async function getChatIntro(token) {
  const resp = await fetch(`${base}/chats/intro`, {
    headers: { ...authHeaders(token) },
  });
  if (!resp.ok) await throwHttpError(resp);
  return resp.json();
}

// 删除一个聊天（连同里面的消息）。服务端校验归属：别人的聊天 403，没有 404，生成中 409。
export async function deleteChat(token, chatId) {
  const resp = await fetch(`${base}/chats/${encodeURIComponent(chatId)}`, {
    method: "DELETE",
    headers: authHeaders(token),
  });
  if (!resp.ok) await throwHttpError(resp);
  return resp.json();
}
