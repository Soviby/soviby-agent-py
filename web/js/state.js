// 登录态。token 存 localStorage，刷新页面不用重新登录。
// 默认令牌 1 小时；勾选「记住这台设备」登录是 30 天。过期后接口返回 401，
// 页面会让人重新登录（聊天记录在服务端，不丢）。

const KEY = "soviby-agent";

export const state = {
  token: null,
  email: "",
  chatId: null, // 当前接上的聊天，null 表示下一条消息新开聊天
};

export function loadAuth() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? "null");
    if (saved && typeof saved.token === "string" && saved.token) {
      state.token = saved.token;
      state.email = typeof saved.email === "string" ? saved.email : "";
      state.chatId = typeof saved.chatId === "string" ? saved.chatId : null;
      return saved;
    }
  } catch {
    localStorage.removeItem(KEY);
  }
  return null;
}

export function saveAuth(token, email) {
  state.token = token;
  state.email = email;
  persist();
}

export function saveChatId(chatId) {
  state.chatId = chatId;
  persist();
}

export function clearAuth() {
  state.token = null;
  state.email = "";
  state.chatId = null;
  localStorage.removeItem(KEY);
}

function persist() {
  localStorage.setItem(
    KEY,
    JSON.stringify({ token: state.token, email: state.email, chatId: state.chatId }),
  );
}
