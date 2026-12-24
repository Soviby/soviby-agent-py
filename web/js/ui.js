// 视图切换、渲染和交互。职责拆分：api.js 管请求，sse.js 管流式解析，state.js 管登录态。

import {
  AuthExpiredError,
  addAdminMcpServer,
  createAdminUser,
  deleteChat,
  deleteAdminMcpServer,
  deleteAdminSkill,
  deleteAdminUser,
  getAppInfo,
  getAdminMcp,
  getAdminMcpLogs,
  getAdminSettings,
  getAdminSkills,
  getAdminUsers,
  getChats,
  getChatIntro,
  getMe,
  getMessages,
  loginGuest,
  loginUser,
  reloadAdminMcp,
  reloadAdminSkills,
  registerUser,
  setAdminSettings,
  updateAdminMcpServer,
  updateAdminSkill,
  updateAdminUser,
} from "./api.js?v=20261222-4"; // api.js 内容变了，带一次性 ?v= 击穿 no-cache 修复前落下的老缓存
import { streamChat } from "./sse.js";
import { clearAuth, loadAuth, saveAuth, saveChatId, state } from "./state.js";

const $ = (id) => document.getElementById(id);

const authView = $("auth-view");
const authForm = $("auth-form");
const authError = $("auth-error");
const authSubmit = $("auth-submit");
const modeLogin = $("mode-login");
const modeRegister = $("mode-register");
const emailInput = $("email");
const passwordInput = $("password");
const rememberRow = $("remember-row");
const rememberMe = $("remember-me");
const guestBtn = $("guest-btn");
const guestTip = $("guest-tip");
const authTip = $("auth-tip");

const appView = $("app-view");
const menuBtn = $("menu-btn");
const sidebar = $("sidebar");
const overlay = $("overlay");
const chatListEl = $("chat-list");
const newChatBtn = $("new-chat-btn");
const logoutBtn = $("logout-btn");
const whoamiEl = $("whoami");
const roleBadge = $("role-badge");
const settingsBtn = $("settings-btn");
const currentChatLabel = $("current-chat");
const messagesEl = $("messages");
const emptyHint = $("empty-hint");
const composer = $("composer");
const textInput = $("text");
const sendBtn = $("send-btn");

// 设置弹窗（管理员）
const settingsOverlay = $("settings-overlay");
const settingsModal = $("settings-modal");
const settingsClose = $("settings-close");
const settingsError = $("settings-error");
const settingsTabs = Array.from(document.querySelectorAll(".settings-tabs .tab"));
const tabUsers = $("tab-users");
const tabSystem = $("tab-system");
const tabMcp = $("tab-mcp");
const tabLogs = $("tab-logs");
const tabSkills = $("tab-skills");
const addUserBtn = $("add-user-btn");
const addUserForm = $("add-user-form");
const addUserCancel = $("add-user-cancel");
const newUserEmail = $("new-user-email");
const newUserPassword = $("new-user-password");
const newUserName = $("new-user-name");
const userListEl = $("user-list");
const regToggle = $("reg-toggle");
const guestToggle = $("guest-toggle");

// MCP / 日志 分页（服务管理 + 实时日志）
const mcpConfigPath = $("mcp-config-path");
const mcpAddBtn = $("mcp-add-btn");
const mcpAddForm = $("mcp-add-form");
const mcpAddCancel = $("mcp-add-cancel");
const mcpReloadBtn = $("mcp-reload-btn");
const mcpServerList = $("mcp-server-list");
const mcpLogEl = $("mcp-log");
const mcpLogClear = $("mcp-log-clear");
const mcpName = $("mcp-name");
const mcpType = $("mcp-type");
const mcpStdioFields = $("mcp-stdio-fields");
const mcpHttpFields = $("mcp-http-fields");
const mcpCommand = $("mcp-command");
const mcpArgs = $("mcp-args");
const mcpEnv = $("mcp-env");
const mcpCwd = $("mcp-cwd");
const mcpUrl = $("mcp-url");
const mcpHeaders = $("mcp-headers");
const mcpTimeout = $("mcp-timeout");
const mcpEnabled = $("mcp-enabled");
const skillsDirEl = $("skills-dir");
const skillsReloadBtn = $("skills-reload-btn");
const skillListEl = $("skill-list");

let registerMode = false;
let busy = false;
// 登录页入口开关（/app/info 下发，管理员可在设置里改）
let registrationOpen = true;
let guestEnabled = true;

// ---------- 登录 / 注册 ----------

function setMode(isRegister) {
  registerMode = isRegister;
  modeLogin.classList.toggle("active", !isRegister);
  modeRegister.classList.toggle("active", isRegister);
  authSubmit.textContent = isRegister ? "注册并登录" : "登录";
  authError.hidden = true;
  rememberRow.hidden = isRegister; // 注册后马上就用，不用记住设备
}

// 注册开关/访客开关变化时刷新登录页的入口
function setAuthEntries(open, enabled) {
  registrationOpen = open;
  guestEnabled = enabled;
  modeRegister.hidden = !open;
  document.querySelector(".mode-switch").classList.toggle("solo", !open);
  guestBtn.hidden = !enabled;
  guestTip.hidden = !enabled;
  authTip.textContent = open
    ? "第一次用就先点「注册」，注册成功会自动登录。"
    : "注册已关闭，如需账号请联系管理员。";
  if (!open && registerMode) setMode(false);
}

modeLogin.addEventListener("click", () => setMode(false));
modeRegister.addEventListener("click", () => setMode(true));

authForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (authSubmit.disabled) return;
  const email = emailInput.value.trim();
  const password = passwordInput.value;
  if (!email || !password) return;
  authError.hidden = true;
  authSubmit.disabled = true;
  try {
    if (registerMode) await registerUser(email, password);
    const token = await loginUser(email, password, !registerMode && rememberMe.checked);
    saveAuth(token, email);
    enterApp();
  } catch (error) {
    authError.textContent = error.message;
    authError.hidden = false;
  } finally {
    authSubmit.disabled = false;
  }
});

// 访客进入：服务端建一个访客账号直接登录，限 1 个会话、5 次对话
guestBtn.addEventListener("click", async () => {
  if (guestBtn.disabled) return;
  guestBtn.disabled = true;
  authError.hidden = true;
  try {
    const token = await loginGuest();
    saveAuth(token, "访客");
    enterApp();
  } catch (error) {
    authError.textContent = error.message;
    authError.hidden = false;
  } finally {
    guestBtn.disabled = false;
  }
});

// ---------- 身份徽章（服务端 /me/info 下发 role，每个身份一个 title） ----------

const ROLE_TITLES = { admin: "管理员", member: "普通用户", guest: "访客" };

let meRole = null; // 记下身份，设置按钮只给管理员

function renderRole(role) {
  const key = typeof role === "string" && role ? role : "member";
  // 名单外的邮箱都是普通用户；以后服务端加新身份，这里配一个 title 就行
  roleBadge.textContent = ROLE_TITLES[key] ?? key;
  roleBadge.className = `role-badge role-${key}`;
  roleBadge.hidden = false;
}

async function applyRole() {
  try {
    const me = await getMe(state.token);
    meRole = typeof me.role === "string" ? me.role : "member";
    renderRole(meRole);
    // 管理员设置的显示名优先；访客显示「访客」
    if (typeof me.name === "string" && me.name) whoamiEl.textContent = me.name;
    settingsBtn.hidden = meRole !== "admin";
  } catch (error) {
    if (error instanceof AuthExpiredError) backToLogin(error.message);
    // 其他失败先不显示徽章，不影响聊天
  }
}

// ---------- 主界面 ----------

function enterApp() {
  authView.hidden = true;
  appView.hidden = false;
  whoamiEl.textContent = state.email;
  void applyRole(); // 顶栏身份徽章
  if (state.chatId) {
    currentChatLabel.textContent = state.chatId;
    void loadHistory(state.chatId); // 重开对话：把服务端留的历史记录渲染出来
  } else {
    void showIntro(); // 没有进行中的聊天：空屏先让 AI 气泡自我介绍
  }
  refreshChats();
  textInput.focus();
}

function backToLogin(message) {
  clearAuth();
  roleBadge.hidden = true;
  settingsBtn.hidden = true;
  meRole = null;
  closeSettings();
  currentChatLabel.textContent = "新聊天";
  clearMessages(); // 换账号回来不留上一个账号的界面残留
  passwordInput.value = "";
  appView.hidden = true;
  authView.hidden = false;
  setMode(false);
  if (message) {
    authError.textContent = message;
    authError.hidden = false;
  }
}

logoutBtn.addEventListener("click", () => backToLogin("已退出登录"));

async function refreshChats() {
  let items;
  try {
    items = await getChats(state.token);
  } catch (error) {
    if (error instanceof AuthExpiredError) backToLogin(error.message);
    return;
  }
  renderChatList(items);
}

function renderChatList(items) {
  chatListEl.replaceChildren();
  if (!items.length) {
    const li = document.createElement("li");
    li.className = "empty-chats";
    li.textContent = "还没有聊天";
    chatListEl.append(li);
    return;
  }
  for (const item of items) {
    const li = document.createElement("li");
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = item.id === state.chatId ? "chat-item active" : "chat-item";
    const preview = document.createElement("span");
    preview.className = "preview";
    preview.textContent = item.preview || "（还没有内容）";
    const cid = document.createElement("span");
    cid.className = "cid";
    cid.textContent = item.id;
    btn.append(preview, cid);
    btn.addEventListener("click", () => openChat(item.id));
    // 删除入口：每个会话都有（含当前会话），删除当前会话后界面清回「新聊天」
    const del = document.createElement("button");
    del.type = "button";
    del.className = "chat-del";
    del.textContent = "✕";
    del.title = "删除这个聊天";
    del.setAttribute("aria-label", `删除聊天：${item.preview || item.id}`);
    del.addEventListener("click", (event) => {
      event.stopPropagation(); // 只删除，不触发打开聊天
      void deleteChatItem(item.id);
    });
    li.append(btn, del);
    chatListEl.append(li);
  }
}

// 删除聊天：确认后调接口；删的是当前打开的聊天就清屏回「新聊天」。
async function deleteChatItem(id) {
  if (!window.confirm("删除这个聊天？里面的聊天记录会一并删除，无法恢复。")) return;
  try {
    await deleteChat(state.token, id);
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    window.alert(`删除失败：${error.message}`);
    return;
  }
  if (state.chatId === id) {
    saveChatId(null);
    currentChatLabel.textContent = "新聊天";
    clearMessages();
    void showIntro(); // 清屏回「新聊天」：欢迎语补上
  }
  refreshChats();
}

function openChat(id) {
  saveChatId(id);
  currentChatLabel.textContent = id;
  clearMessages();
  refreshChats();
  closeDrawer();
  void loadHistory(id);
}

newChatBtn.addEventListener("click", () => {
  saveChatId(null);
  currentChatLabel.textContent = "新聊天";
  clearMessages();
  void showIntro(); // 新会话欢迎语：AI 气泡先自我介绍并列出可用能力
  closeDrawer();
  textInput.focus();
});

// ---------- 新会话欢迎语 ----------
// 「新聊天」空屏先让 AI 气泡自我介绍并列出可用能力（内置工具 / 已连接 MCP / 启用技能）。
// 内容由服务端按运行时真实状态组装（GET /chats/intro），会话创建时同一份落库为第一条消息；
// 这里缓存最近一份，切来切去不闪空屏。

let introCache = null;

function renderIntro(text) {
  clearMessages();
  if (emptyHint.isConnected) emptyHint.remove();
  const bubble = document.createElement("div");
  bubble.className = "msg assistant";
  bubble.textContent = text;
  messagesEl.append(bubble);
  scrollBottom();
}

async function showIntro() {
  if (!state.token) return;
  const seq = ++historySeq; // 和拉历史同一套作废机制：切聊天或发新消息后，在途的欢迎语渲染作废
  if (introCache) renderIntro(introCache); // 先用缓存立即画，拿到新的再替换
  try {
    const data = await getChatIntro(state.token);
    introCache = typeof data.intro === "string" && data.intro ? data.intro : null;
    if (!introCache || seq !== historySeq || state.chatId) return; // 拿到时已经切走或发消息了
    renderIntro(introCache);
  } catch (error) {
    if (error instanceof AuthExpiredError) backToLogin(error.message);
    // 欢迎语拿不到不拦聊天：保留缓存画面或空屏
  }
}

// ---------- 抽屉（手机端聊天列表） ----------

function openDrawer() {
  sidebar.classList.add("open");
  overlay.hidden = false;
}
function closeDrawer() {
  sidebar.classList.remove("open");
  overlay.hidden = true;
}
menuBtn.addEventListener("click", openDrawer);
overlay.addEventListener("click", closeDrawer);

// ---------- 发消息 ----------

composer.addEventListener("submit", (event) => {
  event.preventDefault();
  void send();
});

// 重开对话：把服务端留的历史记录拉回来渲染。
let historySeq = 0; // 换聊天或发新消息时作废还在路上的加载，防止晚到的渲染把新内容冲掉

async function loadHistory(chatId) {
  const seq = ++historySeq;
  let messages;
  try {
    messages = await getMessages(state.token, chatId);
  } catch (error) {
    if (error instanceof AuthExpiredError) {
      backToLogin(error.message);
      return;
    }
    if (seq === historySeq && state.chatId === chatId) {
      const note = addMsg("assistant");
      note.textContent = "历史消息没加载出来，不影响发新消息。";
    }
    return;
  }
  if (seq !== historySeq || state.chatId !== chatId) return; // 已经切到别的聊天了
  clearMessages();
  if (messages.length && emptyHint.isConnected) emptyHint.remove();
  for (const item of messages) {
    addMsg(item.role === "user" ? "user" : "assistant", typeof item.content === "string" ? item.content : "");
  }
}

function clearMessages() {
  messagesEl.replaceChildren(emptyHint);
}

function addMsg(kind, text = "") {
  const div = document.createElement("div");
  div.className = `msg ${kind}`;
  div.textContent = text;
  messagesEl.append(div);
  scrollBottom();
  return div;
}

function scrollBottom() {
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

async function send() {
  const text = textInput.value.trim();
  if (!text || busy || !state.token) return;
  historySeq += 1; // 作废还没渲染完的历史加载
  if (emptyHint.isConnected) emptyHint.remove();
  addMsg("user", text);
  textInput.value = "";

  busy = true;
  sendBtn.disabled = true;
  const bubble = addMsg("assistant");
  bubble.classList.add("thinking");
  // 思考过程面板：模型这轮调的每个技能 / MCP / 工具记一行，收在回答上方的折叠块里
  const stepsBox = document.createElement("details");
  stepsBox.className = "steps";
  stepsBox.hidden = true;
  const stepsSummary = document.createElement("summary");
  stepsSummary.textContent = "思考过程";
  const stepList = document.createElement("div");
  stepList.className = "step-list";
  stepsBox.append(stepsSummary, stepList);
  const textSpan = document.createElement("span");
  textSpan.className = "msg-text";
  bubble.append(stepsBox, textSpan);
  let stepCount = 0;
  const beginAnswer = () => {
    if (!bubble.classList.contains("thinking")) return;
    bubble.classList.remove("thinking");
    textSpan.textContent = "";
  };
  // 把一条 step 事件画进面板（kind：skill=技能 / mcp=MCP 服务 / tool=内置工具）
  const addStep = (step) => {
    stepCount += 1;
    stepsBox.hidden = false;
    stepsBox.open = true;
    stepsSummary.textContent = `思考过程 · ${stepCount} 步`;
    const isResult = step.type === "tool_result";
    const row = document.createElement("div");
    row.className = isResult ? "step-row step-result" : "step-row";
    const icon = document.createElement("span");
    const what = document.createElement("span");
    what.className = "step-what";
    if (isResult) {
      icon.textContent = step.ok ? "✅" : "⚠️";
      what.textContent = `${step.name} 返回`;
      row.title = step.brief || "";
    } else {
      icon.textContent = step.kind === "skill" ? "📖" : step.kind === "mcp" ? "🔌" : "🛠️";
      const where = step.kind === "skill" ? `技能「${step.target}」`
        : step.kind === "mcp" ? `MCP「${step.target}」` : "";
      what.textContent = where ? `调用${where} ${step.name}` : `调用工具 ${step.name}`;
    }
    row.append(icon, what);
    const detailText = isResult ? (step.brief || "") : (step.args || "");
    if (detailText) {
      const detail = document.createElement("span");
      detail.className = "step-args";
      detail.textContent = detailText;
      detail.title = detailText;
      row.append(detail);
    }
    stepList.append(row);
    scrollBottom();
  };

  try {
    const finalId = await streamChat({
      token: state.token,
      text,
      chatId: state.chatId,
      onChat(id) {
        const isNew = !state.chatId;
        saveChatId(id);
        currentChatLabel.textContent = id;
        if (isNew) refreshChats();
      },
      onToken(chunk) {
        beginAnswer();
        textSpan.textContent += chunk;
        scrollBottom();
      },
      onStep(step) {
        addStep(step);
      },
      onDone(finalText) {
        beginAnswer();
        if (finalText) textSpan.textContent = finalText;
        scrollBottom();
      },
      onError(message) {
        beginAnswer();
        bubble.classList.add("error");
        textSpan.textContent = message;
        scrollBottom();
      },
    });
    if (finalId && finalId !== state.chatId) {
      saveChatId(finalId);
      currentChatLabel.textContent = finalId;
    }
  } catch (error) {
    beginAnswer();
    bubble.classList.add("error");
    textSpan.textContent = error.message;
    scrollBottom();
    if (error instanceof AuthExpiredError) backToLogin(error.message);
  } finally {
    busy = false;
    sendBtn.disabled = false;
    refreshChats();
  }
}

// ---------- 设置弹窗（管理员）：用户管理 + 系统开关 ----------

function showSettingsError(message) {
  settingsError.textContent = message;
  settingsError.hidden = false;
}

function openSettings() {
  settingsError.hidden = true;
  addUserForm.hidden = true;
  settingsOverlay.hidden = false;
  settingsModal.hidden = false;
  switchSettingsTab("users");
  void loadAdminUsers();
  void loadAdminSettings();
}

function closeSettings() {
  settingsOverlay.hidden = true;
  settingsModal.hidden = true;
  setMcpActive(false); // 离开 MCP 分页就停日志轮询
}

function switchSettingsTab(name) {
  for (const tab of settingsTabs) tab.classList.toggle("active", tab.dataset.tab === name);
  tabUsers.hidden = name !== "users";
  tabSystem.hidden = name !== "system";
  tabMcp.hidden = name !== "mcp";
  tabLogs.hidden = name !== "logs";
  tabSkills.hidden = name !== "skills";
  // MCP 和日志两个分页共用一套轮询：状态 + 实时日志，切来切去日志不中断
  setMcpActive(name === "mcp" || name === "logs");
  // 技能没有连接状态，不用轮询：每次切入刷一次
  if (name === "skills") void loadSkills();
}

settingsBtn.addEventListener("click", openSettings);
settingsClose.addEventListener("click", closeSettings);
settingsOverlay.addEventListener("click", closeSettings);
for (const tab of settingsTabs) {
  tab.addEventListener("click", () => switchSettingsTab(tab.dataset.tab));
}

// ---- 用户分页 ----

function miniRoleBadge(role) {
  const span = document.createElement("span");
  span.className = `role-badge role-${role}`;
  span.textContent = ROLE_TITLES[role] ?? role;
  return span;
}

async function loadAdminUsers() {
  let users;
  try {
    users = await getAdminUsers(state.token);
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    return showSettingsError(error.message);
  }
  renderAdminUsers(users);
}

function renderAdminUsers(users) {
  userListEl.replaceChildren();
  if (!users.length) {
    const li = document.createElement("li");
    li.className = "empty-chats";
    li.textContent = "还没有用户";
    userListEl.append(li);
    return;
  }
  for (const item of users) userListEl.append(buildUserRow(item));
}

function buildUserRow(item) {
  const li = document.createElement("li");
  li.className = "user-row";

  const info = document.createElement("div");
  info.className = "user-info";
  const emailEl = document.createElement("span");
  emailEl.className = "user-email";
  emailEl.textContent = item.email;
  const nameEl = document.createElement("span");
  nameEl.className = "user-name";
  nameEl.textContent = item.name ? item.name : "（未设置名称）";
  info.append(emailEl, nameEl);

  const actions = document.createElement("div");
  actions.className = "user-actions";
  const renameBtn = document.createElement("button");
  renameBtn.type = "button";
  renameBtn.textContent = "改名";
  const pwdBtn = document.createElement("button");
  pwdBtn.type = "button";
  pwdBtn.textContent = "改密码";
  const delBtn = document.createElement("button");
  delBtn.type = "button";
  delBtn.className = "danger";
  delBtn.textContent = "删除";
  if (item.email === state.email) {
    // 不能删自己：服务端也会拦
    delBtn.disabled = true;
    delBtn.title = "不能删除自己的账号";
  }
  renameBtn.addEventListener("click", () => startInlineEdit(item, li, "name"));
  pwdBtn.addEventListener("click", () => startInlineEdit(item, li, "password"));
  delBtn.addEventListener("click", async () => {
    if (!window.confirm(`删除用户 ${item.email}？名下的聊天记录会一并删除。`)) return;
    try {
      await deleteAdminUser(state.token, item.id);
      void loadAdminUsers();
    } catch (error) {
      if (error instanceof AuthExpiredError) return backToLogin(error.message);
      showSettingsError(error.message);
    }
  });
  actions.append(renameBtn, pwdBtn, delBtn);

  li.append(info, miniRoleBadge(item.role), actions);
  return li;
}

// 改名/改密码的行内编辑：把整行换成一个输入框，保存或取消后重新拉列表
function startInlineEdit(item, li, mode) {
  li.replaceChildren();
  const form = document.createElement("form");
  form.className = "inline-form";
  const input = document.createElement("input");
  if (mode === "name") {
    input.type = "text";
    input.maxLength = 40;
    input.value = item.name || "";
    input.placeholder = "显示名，留空清除";
  } else {
    input.type = "password";
    input.minLength = 8;
    input.required = true;
    input.placeholder = "新密码，至少 8 位";
  }
  const save = document.createElement("button");
  save.type = "submit";
  save.className = "primary";
  save.textContent = "保存";
  const cancel = document.createElement("button");
  cancel.type = "button";
  cancel.className = "ghost";
  cancel.textContent = "取消";
  cancel.addEventListener("click", () => void loadAdminUsers());
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    save.disabled = true;
    const patch = mode === "name" ? { name: input.value } : { password: input.value };
    try {
      await updateAdminUser(state.token, item.id, patch);
      settingsError.hidden = true;
      void loadAdminUsers();
    } catch (error) {
      if (error instanceof AuthExpiredError) return backToLogin(error.message);
      showSettingsError(error.message);
      save.disabled = false;
    }
  });
  form.append(input, save, cancel);
  li.append(form);
  input.focus();
}

addUserBtn.addEventListener("click", () => {
  settingsError.hidden = true;
  addUserForm.hidden = !addUserForm.hidden;
  if (!addUserForm.hidden) newUserEmail.focus();
});
addUserCancel.addEventListener("click", () => {
  addUserForm.hidden = true;
});

addUserForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitBtn = addUserForm.querySelector("button[type=submit]");
  submitBtn.disabled = true;
  settingsError.hidden = true;
  try {
    await createAdminUser(state.token, {
      email: newUserEmail.value.trim(),
      password: newUserPassword.value,
      name: newUserName.value.trim(),
    });
    newUserEmail.value = "";
    newUserPassword.value = "";
    newUserName.value = "";
    addUserForm.hidden = true;
    void loadAdminUsers();
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    showSettingsError(error.message);
  } finally {
    submitBtn.disabled = false;
  }
});

// ---- 系统分页：注册开关 / 访客开关 ----

async function loadAdminSettings() {
  let data;
  try {
    data = await getAdminSettings(state.token);
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    return showSettingsError(error.message);
  }
  regToggle.checked = data.registrationOpen !== false;
  guestToggle.checked = data.guestEnabled !== false;
}

async function applySwitch(patch) {
  try {
    const data = await setAdminSettings(state.token, patch);
    setAuthEntries(data.registrationOpen !== false, data.guestEnabled !== false);
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    showSettingsError(error.message);
    void loadAdminSettings(); // 改失败就把勾选回读成服务端的真实状态
  }
}

regToggle.addEventListener("change", () => void applySwitch({ registrationOpen: regToggle.checked }));
guestToggle.addEventListener("change", () => void applySwitch({ guestEnabled: guestToggle.checked }));

// ---- MCP 分页：服务管理（stdio / 流式 HTTP）+ 实时日志 ----

const MCP_STATE_TEXT = { connected: "已连接", connecting: "连接中", failed: "失败", disabled: "已停用" };
const MCP_TRANSPORT_TEXT = { stdio: "stdio", http: "流式 HTTP" };

let mcpActive = false; // MCP/日志分页当前是否可见：可见才轮询日志和状态
let mcpLogTimer = null;
let mcpLogSince = 0; // 已读到哪一行，下次只拿新的
let mcpStatusFingerprint = ""; // 状态没变化就不重画列表
let mcpLastStatus = null; // 最近一次状态数据：展开/收起工具清单时要整表重画
const mcpToolOpen = new Set(); // 展开了工具清单的服务名（重画后仍记住展开状态）

function setMcpActive(on) {
  if (on === mcpActive) return;
  mcpActive = on;
  if (on) {
    void loadMcpStatus();
    startMcpLog();
  } else if (mcpLogTimer !== null) {
    clearInterval(mcpLogTimer);
    mcpLogTimer = null;
  }
}

function appendMcpLogLine(line) {
  const div = document.createElement("div");
  const level = line.level === "error" ? "is-error" : line.level === "warn" ? "is-warn" : "is-info";
  div.className = `mcp-log-line ${level}`;
  const time = new Date((line.ts || 0) * 1000);
  const clock =
    `${String(time.getHours()).padStart(2, "0")}:${String(time.getMinutes()).padStart(2, "0")}:` +
    `${String(time.getSeconds()).padStart(2, "0")}`;
  const tag = line.server && line.server !== "-" ? `[${line.server}]` : "";
  div.textContent = `${clock}${tag} ${line.message}`;
  const nearBottom = mcpLogEl.scrollHeight - mcpLogEl.scrollTop - mcpLogEl.clientHeight < 40;
  mcpLogEl.append(div);
  while (mcpLogEl.childElementCount > 400) mcpLogEl.firstElementChild.remove(); // 界面上限 400 行，够看
  if (nearBottom) mcpLogEl.scrollTop = mcpLogEl.scrollHeight; // 用户没往上翻就自动跟随
}

function startMcpLog() {
  mcpLogSince = 0;
  mcpLogEl.replaceChildren();
  if (mcpLogTimer !== null) clearInterval(mcpLogTimer);
  const tick = async () => {
    if (!mcpActive) return;
    try {
      const data = await getAdminMcpLogs(state.token, mcpLogSince);
      if (Array.isArray(data.lines)) {
        for (const line of data.lines) appendMcpLogLine(line);
        if (typeof data.next === "number") mcpLogSince = data.next;
      }
    } catch (error) {
      if (error instanceof AuthExpiredError) {
        setMcpActive(false);
        return backToLogin(error.message);
      }
      // 网络抖动就静默跳过，下一轮再拿
    }
    void loadMcpStatus(); // 状态跟着日志一起刷（连接中 → 已连接 → 工具数变化）
  };
  void tick();
  mcpLogTimer = setInterval(tick, 1500);
}

async function loadMcpStatus() {
  let data;
  try {
    data = await getAdminMcp(state.token);
  } catch (error) {
    if (error instanceof AuthExpiredError) {
      setMcpActive(false);
      return backToLogin(error.message);
    }
    return; // 轮询静默失败
  }
  const fingerprint = JSON.stringify(data);
  if (fingerprint === mcpStatusFingerprint) return;
  mcpStatusFingerprint = fingerprint;
  mcpLastStatus = data;
  renderMcpServers(data);
}

function renderMcpServers(data) {
  mcpConfigPath.textContent = data.configPath || "";
  const servers = Array.isArray(data.servers) ? data.servers : [];
  mcpServerList.replaceChildren();
  if (!servers.length) {
    const li = document.createElement("li");
    li.className = "empty-chats";
    li.textContent = "还没有 MCP 服务。点「添加服务」，或手编配置文件后点「重新加载」。";
    mcpServerList.append(li);
    return;
  }
  for (const item of servers) mcpServerList.append(buildMcpRow(item));
}

function buildMcpRow(item) {
  const li = document.createElement("li");
  li.className = "mcp-row";
  if (!item.enabled) li.classList.add("is-disabled");

  const main = document.createElement("div");
  main.className = "mcp-main";
  const nameEl = document.createElement("span");
  nameEl.className = "mcp-name";
  nameEl.textContent = item.name;
  const badge = document.createElement("span");
  badge.className = `mcp-badge mcp-${item.transport}`;
  badge.textContent = MCP_TRANSPORT_TEXT[item.transport] ?? item.transport;
  const stateEl = document.createElement("span");
  stateEl.className =
    `mcp-state ${item.status === "connected" ? "is-ok" : item.status === "failed" ? "is-failed" : "is-off"}`;
  stateEl.textContent = MCP_STATE_TEXT[item.status] ?? item.status;
  const countEl = document.createElement("span");
  countEl.className = "mcp-count";
  countEl.textContent = `${item.toolCount ?? (item.tools || []).length} 个工具`;
  main.append(nameEl, badge, stateEl, countEl);

  // 连接目标：stdio 显示完整命令行，HTTP 显示地址
  const target = document.createElement("div");
  target.className = "mcp-target";
  target.textContent = item.transport === "stdio"
    ? [item.command, ...(item.args || [])].join(" ")
    : String(item.url || "");
  target.title = target.textContent;

  li.append(main, target);

  if (item.error) {
    const errorEl = document.createElement("div");
    errorEl.className = "mcp-error";
    errorEl.textContent = item.error;
    li.append(errorEl);
  }

  const tools = item.tools || [];
  if (tools.length) {
    const toolsEl = document.createElement("div");
    toolsEl.className = "mcp-tools";
    for (const name of tools.slice(0, 8)) {
      const chip = document.createElement("code");
      chip.textContent = name;
      toolsEl.append(chip);
    }
    if (tools.length > 8) {
      const more = document.createElement("span");
      more.className = "mcp-more";
      more.textContent = `+${tools.length - 8}`;
      toolsEl.append(more);
    }
    li.append(toolsEl);
  }

  // 「查看工具」展开的完整清单：工具名 + 描述（toolDetails 由服务端连接时收集）
  const details = Array.isArray(item.toolDetails) ? item.toolDetails : [];
  if (details.length && mcpToolOpen.has(item.name)) {
    const box = document.createElement("div");
    box.className = "mcp-toolbox";
    for (const tool of details) {
      const row = document.createElement("div");
      row.className = "mcp-toolbox-row";
      const toolName = document.createElement("code");
      toolName.textContent = tool.name || "";
      const desc = document.createElement("span");
      desc.className = "mcp-toolbox-desc";
      desc.textContent = tool.description || "（无描述）";
      row.append(toolName, desc);
      box.append(row);
    }
    li.append(box);
  }

  if (item.note) {
    const noteEl = document.createElement("div");
    noteEl.className = "mcp-target";
    noteEl.textContent = item.note;
    li.append(noteEl);
  }

  const actions = document.createElement("div");
  actions.className = "mcp-actions";
  const viewToolsBtn = details.length ? document.createElement("button") : null;
  if (viewToolsBtn) {
    viewToolsBtn.type = "button";
    viewToolsBtn.textContent = mcpToolOpen.has(item.name) ? "收起工具" : "查看工具";
    viewToolsBtn.addEventListener("click", () => {
      if (mcpToolOpen.has(item.name)) mcpToolOpen.delete(item.name);
      else mcpToolOpen.add(item.name);
      if (mcpLastStatus) renderMcpServers(mcpLastStatus); // 整表重画，展开状态由 mcpToolOpen 记住
    });
  }
  const toggleBtn = document.createElement("button");
  toggleBtn.type = "button";
  toggleBtn.textContent = item.enabled ? "停用" : "启用";
  toggleBtn.addEventListener("click", async () => {
    toggleBtn.disabled = true;
    try {
      await updateAdminMcpServer(state.token, item.name, { enabled: !item.enabled });
      settingsError.hidden = true;
      mcpStatusFingerprint = "";
      void loadMcpStatus();
    } catch (error) {
      if (error instanceof AuthExpiredError) return backToLogin(error.message);
      showSettingsError(error.message);
      toggleBtn.disabled = false;
    }
  });
  const delBtn = document.createElement("button");
  delBtn.type = "button";
  delBtn.className = "danger";
  delBtn.textContent = "删除";
  delBtn.addEventListener("click", async () => {
    if (!window.confirm(`删除 MCP 服务 ${item.name}？配置文件里的条目会一并删除。`)) return;
    delBtn.disabled = true;
    try {
      await deleteAdminMcpServer(state.token, item.name);
      settingsError.hidden = true;
      mcpStatusFingerprint = "";
      void loadMcpStatus();
    } catch (error) {
      if (error instanceof AuthExpiredError) return backToLogin(error.message);
      showSettingsError(error.message);
      delBtn.disabled = false;
    }
  });
  if (viewToolsBtn) actions.append(viewToolsBtn);
  actions.append(toggleBtn, delBtn);
  li.append(actions);
  return li;
}

// KEY=VALUE / KEY: VALUE 逐行解析；# 开头的行当注释跳过
function parseMcpLines(text, splitter) {
  const result = {};
  for (const rawLine of String(text).split("\n")) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    const index = line.indexOf(splitter);
    if (index <= 0) continue;
    result[line.slice(0, index).trim()] = line.slice(index + splitter.length).trim();
  }
  return result;
}

function setMcpFormType(isStdio) {
  mcpStdioFields.hidden = !isStdio;
  mcpHttpFields.hidden = isStdio;
  // required 跟着类型走，别让隐藏字段卡住提交
  mcpCommand.required = isStdio;
  mcpUrl.required = !isStdio;
}

mcpType.addEventListener("change", () => setMcpFormType(mcpType.value === "stdio"));
setMcpFormType(true);

mcpAddBtn.addEventListener("click", () => {
  settingsError.hidden = true;
  mcpAddForm.hidden = !mcpAddForm.hidden;
  if (!mcpAddForm.hidden) mcpName.focus();
});
mcpAddCancel.addEventListener("click", () => {
  mcpAddForm.hidden = true;
});

mcpAddForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const submitBtn = mcpAddForm.querySelector("button[type=submit]");
  submitBtn.disabled = true;
  settingsError.hidden = true;
  const isStdio = mcpType.value === "stdio";
  const payload = { name: mcpName.value.trim(), enabled: mcpEnabled.checked };
  if (mcpTimeout.value) payload.timeout = Number(mcpTimeout.value);
  if (isStdio) {
    payload.command = mcpCommand.value.trim();
    payload.args = mcpArgs.value.split("\n").map((item) => item.trim()).filter((item) => item && !item.startsWith("#"));
    payload.env = parseMcpLines(mcpEnv.value, "=");
    if (mcpCwd.value.trim()) payload.cwd = mcpCwd.value.trim();
  } else {
    payload.url = mcpUrl.value.trim();
    payload.headers = parseMcpLines(mcpHeaders.value, ":");
  }
  try {
    await addAdminMcpServer(state.token, payload);
    mcpAddForm.reset();
    setMcpFormType(true);
    mcpAddForm.hidden = true;
    mcpStatusFingerprint = "";
    void loadMcpStatus();
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    showSettingsError(error.message);
  } finally {
    submitBtn.disabled = false;
  }
});

mcpReloadBtn.addEventListener("click", async () => {
  mcpReloadBtn.disabled = true;
  try {
    await reloadAdminMcp(state.token);
    settingsError.hidden = true;
    appendMcpLogLine({ seq: 0, ts: Date.now() / 1000, level: "info", server: "-", message: "已触发重新加载，断开后重连全部服务…" });
    mcpStatusFingerprint = "";
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    showSettingsError(error.message);
  } finally {
    mcpReloadBtn.disabled = false;
  }
});

mcpLogClear.addEventListener("click", () => {
  mcpLogEl.replaceChildren();
});

// ---- 技能分页：data/skills/ 下的技能（清单进系统提示，模型按需读取） ----

const skillFilesOpen = new Set(); // 展开了文件清单的技能名（刷新后仍记住）

async function loadSkills() {
  let data;
  try {
    data = await getAdminSkills(state.token);
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    return showSettingsError(error.message);
  }
  renderSkillList(data);
}

function renderSkillList(data) {
  skillsDirEl.textContent = data.skillsDir || "";
  const skills = Array.isArray(data.skills) ? data.skills : [];
  skillListEl.replaceChildren();
  if (!skills.length) {
    const li = document.createElement("li");
    li.className = "empty-chats";
    li.textContent = "还没有技能。把技能文件夹放到上面的目录，再点「重新加载」。";
    skillListEl.append(li);
    return;
  }
  for (const item of skills) skillListEl.append(buildSkillRow(item));
}

function buildSkillRow(item) {
  const li = document.createElement("li");
  li.className = "mcp-row";
  if (!item.enabled) li.classList.add("is-disabled");

  const main = document.createElement("div");
  main.className = "mcp-main";
  const nameEl = document.createElement("span");
  nameEl.className = "mcp-name";
  nameEl.textContent = item.name;
  main.append(nameEl);
  if (item.builtin) {
    const badge = document.createElement("span");
    badge.className = "mcp-badge";
    badge.textContent = "内置";
    main.append(badge);
  }
  const stateEl = document.createElement("span");
  stateEl.className = `mcp-state ${item.error ? "is-failed" : item.enabled ? "is-ok" : "is-off"}`;
  stateEl.textContent = item.error ? "异常" : item.enabled ? "启用中" : "已停用";
  const countEl = document.createElement("span");
  countEl.className = "mcp-count";
  const kb = Math.max(1, Math.round((item.sizeBytes ?? 0) / 1024));
  countEl.textContent = `${item.fileCount ?? 0} 个文件 · ${kb} KB`;
  main.append(stateEl, countEl);

  const desc = document.createElement("div");
  desc.className = item.error ? "mcp-error" : "mcp-target";
  desc.textContent = item.error || item.description || "（无描述）";
  if (!item.error) desc.title = desc.textContent;
  li.append(main, desc);

  // 「查看文件」展开的完整文件清单（相对路径）
  const files = Array.isArray(item.files) ? item.files : [];
  if (files.length && skillFilesOpen.has(item.name)) {
    const box = document.createElement("div");
    box.className = "mcp-toolbox";
    for (const file of files) {
      const row = document.createElement("div");
      row.className = "mcp-toolbox-row";
      const code = document.createElement("code");
      code.textContent = file;
      row.append(code);
      box.append(row);
    }
    li.append(box);
  }

  const actions = document.createElement("div");
  actions.className = "mcp-actions";
  if (files.length) {
    const filesBtn = document.createElement("button");
    filesBtn.type = "button";
    filesBtn.textContent = skillFilesOpen.has(item.name) ? "收起文件" : `查看文件（${files.length}）`;
    filesBtn.addEventListener("click", () => {
      if (skillFilesOpen.has(item.name)) skillFilesOpen.delete(item.name);
      else skillFilesOpen.add(item.name);
      void loadSkills(); // 列表小，直接重拉（顺带拿到最新状态）
    });
    actions.append(filesBtn);
  }
  if (!item.error) {
    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.textContent = item.enabled ? "停用" : "启用";
    toggleBtn.addEventListener("click", async () => {
      toggleBtn.disabled = true;
      try {
        await updateAdminSkill(state.token, item.name, { enabled: !item.enabled });
        settingsError.hidden = true;
        void loadSkills();
      } catch (error) {
        if (error instanceof AuthExpiredError) return backToLogin(error.message);
        showSettingsError(error.message);
        toggleBtn.disabled = false;
      }
    });
    actions.append(toggleBtn);
  }
  const delBtn = document.createElement("button");
  delBtn.type = "button";
  delBtn.className = "danger";
  delBtn.textContent = "删除";
  delBtn.addEventListener("click", async () => {
    if (!window.confirm(`删除技能 ${item.name}？技能目录会从服务器上整个删除。`)) return;
    delBtn.disabled = true;
    try {
      await deleteAdminSkill(state.token, item.name);
      settingsError.hidden = true;
      void loadSkills();
    } catch (error) {
      if (error instanceof AuthExpiredError) return backToLogin(error.message);
      showSettingsError(error.message);
      delBtn.disabled = false;
    }
  });
  actions.append(delBtn);
  li.append(actions);
  return li;
}

skillsReloadBtn.addEventListener("click", async () => {
  skillsReloadBtn.disabled = true;
  try {
    const data = await reloadAdminSkills(state.token); // 同步扫描，返回即最新
    settingsError.hidden = true;
    renderSkillList(data);
  } catch (error) {
    if (error instanceof AuthExpiredError) return backToLogin(error.message);
    showSettingsError(error.message);
  } finally {
    skillsReloadBtn.disabled = false;
  }
});

// ---------- 助手名字（服务端配置下发） ----------

async function applyBrand() {
  try {
    const info = await getAppInfo();
    if (info && info.name) {
      document.title = info.name;
      for (const el of document.querySelectorAll("[data-brand]")) el.textContent = info.name;
    }
    // 登录页入口跟着服务端开关走（老服务端没有这两个字段时都按开着算）
    setAuthEntries(info.registrationOpen !== false, info.guestEnabled !== false);
  } catch {
    // 拿不到就用页面里写好的缺省名字
  }
}

// ---------- 启动 ----------

setMode(false);
void applyBrand();
const saved = loadAuth();
if (saved?.token) {
  // token 有效期一小时，先拉一次聊天列表顺便验证它还有效
  getChats(saved.token)
    .then((items) => {
      enterApp();
      renderChatList(items);
    })
    .catch(() => backToLogin("上次登录已过期，请重新登录"));
} else {
  authView.hidden = false;
}
