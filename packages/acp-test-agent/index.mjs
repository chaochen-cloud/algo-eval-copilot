#!/usr/bin/env node
// Minimal ACP agent used for protocol-level tests and local demos. No model calls.
import readline from "node:readline";
import { randomUUID } from "node:crypto";

const rl = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });

let nextId = 0;
const pending = new Map(); // client request id -> {resolve, reject}
const sessions = new Map(); // sessionId -> {cancelled, running}

function write(obj) {
  process.stdout.write(JSON.stringify(obj) + "\n");
}

function notify(method, params) {
  write({ jsonrpc: "2.0", method, params });
}

function requestClient(method, params) {
  nextId += 1;
  const id = nextId;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    write({ jsonrpc: "2.0", id, method, params });
  });
}

function respond(id, result) {
  write({ jsonrpc: "2.0", id, result: result ?? {} });
}

function respondError(id, code, message) {
  write({ jsonrpc: "2.0", id, error: { code, message } });
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function streamText(sessionId, text, state, chunkSize = 6, delay = 18) {
  const id = `msg_${randomUUID().slice(0, 8)}`;
  for (let i = 0; i < text.length; i += chunkSize) {
    if (state.cancelled) return false;
    notify("session/update", {
      sessionId,
      update: {
        sessionUpdate: "agent_message_chunk",
        content: { type: "text", text: text.slice(i, i + chunkSize) },
      },
    });
    if (delay > 0) await sleep(delay);
  }
  if (state.cancelled) return false;
  return true;
}

async function sendThought(sessionId, text, state) {
  if (state.cancelled) return;
  notify("session/update", {
    sessionId,
    update: {
      sessionUpdate: "agent_thought_chunk",
      content: { type: "text", text },
    },
  });
  await sleep(40);
}

async function handlePrompt(id, params) {
  const sessionId = params?.sessionId;
  const session = sessions.get(sessionId);
  if (!session) {
    respondError(id, -32602, "Unknown session");
    return;
  }
  if (session.running) {
    respondError(id, -32600, "Session is already running");
    return;
  }
  const promptParts = Array.isArray(params.prompt) ? params.prompt : [];
  const text = promptParts
    .filter((part) => part?.type === "text" && typeof part.text === "string")
    .map((part) => part.text)
    .join("\n")
    .trim();
  if (!text) {
    respondError(id, -32602, "Prompt is empty");
    return;
  }
  session.running = true;
  session.cancelled = false;
  try {
    const toolCallId = `call_${randomUUID().slice(0, 8)}`;
    notify("session/update", {
      sessionId,
      update: {
        sessionUpdate: "tool_call",
        toolCallId,
        title: "读取评测项目上下文",
        kind: "read",
        status: "in_progress",
        rawInput: { action: "inspect_project", prompt: text.slice(0, 120) },
      },
    });
    await sleep(120);

    const needsPermission = /权限|审批|permission|approve/i.test(text);
    let allowed = true;
    if (needsPermission) {
      let outcome;
      try {
        outcome = await requestClient("session/request_permission", {
          sessionId,
          toolCall: {
            toolCallId: `perm_${randomUUID().slice(0, 8)}`,
            title: "运行评测命令 evalctl runs create",
            kind: "execute",
            status: "pending",
            rawInput: { command: "evalctl runs create --name demo" },
          },
          options: [
            { optionId: "allow_once", name: "允许一次", kind: "allow_once" },
            { optionId: "allow_always", name: "始终允许", kind: "allow_always" },
            { optionId: "reject_once", name: "拒绝", kind: "reject_once" },
          ],
        });
      } catch {
        outcome = { outcome: { outcome: "cancelled" } };
      }
      const result = outcome?.outcome;
      allowed = result?.outcome === "selected" && String(result?.optionId || "").startsWith("allow");
    }

    notify("session/update", {
      sessionId,
      update: {
        sessionUpdate: "tool_call_update",
        toolCallId,
        status: allowed ? "completed" : "failed",
        rawOutput: { ok: allowed, note: allowed ? "上下文已加载" : "操作被拒绝" },
      },
    });

    if (session.cancelled) {
      respond(id, { stopReason: "cancelled" });
      return;
    }
    if (!allowed) {
      await streamText(sessionId, "已拒绝该操作，本次不会执行任何评测命令。", session);
      respond(id, { stopReason: "end_turn" });
      return;
    }

    await sendThought(
      sessionId,
      "这是内置测试 Agent：我将模拟一次带工具调用和流式输出的回复，用于验证 ACP 链路。",
      session
    );

    if (session.cancelled) {
      respond(id, { stopReason: "cancelled" });
      return;
    }

    const excerpt = text.length > 80 ? text.slice(0, 80) + "…" : text;
    const reply = [
      needsPermission ? `已获得授权，继续执行评测流程。` : null,
      needsPermission ? "" : null,
      `收到你的消息：「${excerpt}」。`,
      "",
      "这是来自 **内置测试 Agent** 的模拟回复，已通过原生 ACP（stdio JSON-RPC）完成：",
      "1. 工具调用事件与状态更新",
      "2. 思考片段与流式文本输出",
      needsPermission ? "3. 权限审批请求与结果回传" : "3. 当前请求未触发审批（消息包含“权限/审批”可测试审批卡片）",
      "",
      "接入真实 Qoder CLI 后，我会直接调用评测平台工具完成数据集、评测运行与对比报告。",
    ]
      .filter((line) => line !== null)
      .join("\n");
    const slow = /slow|慢速/i.test(text);
    const done = await streamText(sessionId, reply, session, slow ? 4 : 8, slow ? 90 : 20);
    respond(id, { stopReason: done ? "end_turn" : "cancelled" });
  } finally {
    session.running = false;
  }
}

rl.on("line", (line) => {
  const text = line.trim();
  if (!text) return;
  let msg;
  try {
    msg = JSON.parse(text);
  } catch {
    return;
  }
  if (typeof msg.method !== "string") {
    // Response to a client request (e.g. permission)
    const entry = pending.get(msg.id);
    if (entry) {
      pending.delete(msg.id);
      if (msg.error) entry.reject(new Error(msg.error.message || "Client error"));
      else entry.resolve(msg.result);
    }
    return;
  }
  const { id, method, params } = msg;
  if (method === "initialize") {
    respond(id, {
      protocolVersion: 1,
      agentInfo: { name: "acp-test-agent", title: "内置测试 Agent", version: "0.1.0" },
      agentCapabilities: {
        loadSession: false,
        promptCapabilities: { image: false, audio: false, embeddedContext: false },
      },
      authMethods: [],
    });
    return;
  }
  if (method === "session/new") {
    const sessionId = randomUUID();
    sessions.set(sessionId, { cancelled: false, running: false });
    respond(id, { sessionId });
    return;
  }
  if (method === "session/prompt") {
    handlePrompt(id, params).catch((err) => respondError(id, -32603, String(err?.message || err)));
    return;
  }
  if (method === "session/cancel") {
    const session = sessions.get(params?.sessionId);
    if (session) session.cancelled = true;
    return;
  }
  if (id !== undefined) {
    respondError(id, -32601, `Method not found: ${method}`);
  }
});

rl.on("close", () => {
  for (const entry of pending.values()) entry.reject(new Error("Client closed"));
  process.exit(0);
});
