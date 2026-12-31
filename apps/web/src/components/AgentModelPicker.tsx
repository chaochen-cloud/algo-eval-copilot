import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import { api } from "../api";
import type { AgentDiscovery, AgentHealth, AgentProfile } from "../types";
import { Spinner } from "./ui";

export interface AgentModelChoice {
  agent_profile_id: string;
  model: string | null;
}

interface AgentChoice {
  id: string;
  profileId: string | null;
  name: string;
  kind: string;
  command: string;
  args: string[];
  env: Record<string, string>;
  health?: AgentHealth;
}

function useAgentModels(agentId: string) {
  const [models, setModels] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const reload = useCallback(() => {
    setLoading(true);
    setError(null);
    api
      .agentModels(agentId)
      .then((data) => {
        setModels(data.models || []);
        if (data.error) setError(data.error);
      })
      .catch((err: any) => setError(err?.message || "无法获取模型列表"))
      .finally(() => setLoading(false));
  }, [agentId]);
  useEffect(() => {
    reload();
  }, [reload]);
  return { models, error, loading, reload };
}

export default function AgentModelPicker({
  value,
  onChange,
  disabled = false,
  modelLabel = "模型",
}: {
  value: AgentModelChoice;
  onChange: (choice: AgentModelChoice) => void;
  disabled?: boolean;
  modelLabel?: string;
}) {
  const [agents, setAgents] = useState<AgentProfile[]>([]);
  const [discovery, setDiscovery] = useState<AgentDiscovery | null>(null);
  const [discovering, setDiscovering] = useState(false);
  const [modelChoice, setModelChoice] = useState(value.model || "");
  const [customModel, setCustomModel] = useState(value.model || "");
  const [agentError, setAgentError] = useState<string | null>(null);
  const { models, error: modelsError, loading: modelsLoading, reload } = useAgentModels(value.agent_profile_id);

  const loadAgents = useCallback(() => {
    api.agents().then(setAgents).catch(() => undefined);
  }, []);

  const refreshDiscovery = useCallback(() => {
    setDiscovering(true);
    api
      .discoverAgents()
      .then((d) => {
        setDiscovery(d);
        setAgents(d.profiles.map((p) => p.agent));
      })
      .catch(() => undefined)
      .finally(() => setDiscovering(false));
  }, []);

  useEffect(() => {
    loadAgents();
    refreshDiscovery();
  }, [loadAgents, refreshDiscovery]);

  const prevAgent = useRef(value.agent_profile_id);
  useEffect(() => {
    if (prevAgent.current !== value.agent_profile_id) {
      prevAgent.current = value.agent_profile_id;
      setModelChoice("");
      setCustomModel("");
    }
  }, [value.agent_profile_id]);

  useEffect(() => {
    if (models.length === 0) return;
    if (value.model && !models.includes(value.model)) {
      setModelChoice("__custom");
      setCustomModel(value.model);
    } else {
      setModelChoice(value.model || "");
    }
  }, [models, value.model]);

  const choices: AgentChoice[] = [
    ...agents.map((p) => ({ ...p, profileId: p.id, health: discovery?.profiles.find((x) => x.agent.id === p.id)?.health })),
    ...(discovery?.candidates || [])
      .filter((c) => c.health.ok && !c.profile_id)
      .map((c) => ({ ...c, id: `candidate:${c.id}`, profileId: null })),
  ];
  if (!choices.some((c) => c.profileId === value.agent_profile_id)) {
    choices.unshift({ id: value.agent_profile_id, profileId: value.agent_profile_id, name: value.agent_profile_id, kind: "acp", command: "", args: [], env: {} });
  }

  const emitModel = (choice: string, custom: string) => {
    const model = choice === "__custom" ? custom.trim() || null : choice || null;
    onChange({ agent_profile_id: value.agent_profile_id, model });
  };

  const onAgentChange = async (choiceId: string) => {
    const choice = choices.find((c) => c.id === choiceId);
    if (!choice) return;
    setAgentError(null);
    let profileId = choice.profileId;
    if (!profileId) {
      try {
        const created = await api.createAgent({ name: choice.name, kind: choice.kind as "acp" | "qoder", command: choice.command, args: choice.args, env: choice.env });
        profileId = created.id;
        setAgents((prev) => (prev.some((p) => p.id === created.id) ? prev : [...prev, created]));
      } catch (err: any) {
        setAgentError(err?.message || "保存 Agent 失败");
        return;
      }
    }
    onChange({ agent_profile_id: profileId, model: null });
  };

  return (
    <div className="spec-dim-head">
      <label className="field">
        <span className="field-label">Agent</span>
        <div className="mode-select-row">
          <select className="select" value={value.agent_profile_id} onChange={(e) => void onAgentChange(e.target.value)} disabled={disabled || discovering}>
            {choices.map((c) => (
              <option key={c.id} value={c.profileId || c.id}>
                {c.name}{c.profileId ? "" : "（新发现）"}
              </option>
            ))}
          </select>
          <button className="icon-btn" title="重新发现 Agent" onClick={refreshDiscovery} disabled={discovering}>
            {discovering ? <Spinner size={14} /> : <RefreshCw size={14} />}
          </button>
        </div>
        {agentError && <span className="field-hint">{agentError}</span>}
      </label>
      <label className="field">
        <span className="field-label">{modelLabel}</span>
        <div className="mode-select-row">
          <select
            className="select"
            value={modelChoice}
            onChange={(e) => { setModelChoice(e.target.value); emitModel(e.target.value, customModel); }}
            disabled={disabled}
          >
            <option value="">默认模型</option>
            {models.map((m) => (
              <option key={m} value={m}>{m}</option>
            ))}
            <option value="__custom">自定义…</option>
          </select>
          <button className="icon-btn" title="刷新模型列表" onClick={reload} disabled={modelsLoading}>
            {modelsLoading ? <Spinner size={14} /> : <RefreshCw size={14} />}
          </button>
        </div>
        {modelChoice === "__custom" && (
          <input
            className="input"
            value={customModel}
            onChange={(e) => { setCustomModel(e.target.value); emitModel("__custom", e.target.value); }}
            placeholder="输入模型名称"
            disabled={disabled}
          />
        )}
        {modelsError && <span className="field-hint">模型列表不可用（{modelsError}），可选择「自定义…」手动输入。</span>}
      </label>
    </div>
  );
}