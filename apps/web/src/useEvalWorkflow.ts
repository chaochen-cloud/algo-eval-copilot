import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api";
import type { EvalReport, EvalSpec, EvalTable, Execution, InspectionState, Project, ProjectWorkflow, ReportPreset } from "./types";

export interface EvalWorkflowState {
  workflow: ProjectWorkflow;
  tables: EvalTable[];
  specs: EvalSpec[];
  executions: Execution[];
  reports: EvalReport[];
  loading: boolean;
  busy: boolean;
  error: string | null;
  currentTable: EvalTable | null;
  currentSpec: EvalSpec | null;
  currentExecution: Execution | null;
  currentReport: EvalReport | null;
  inspection: InspectionState | null;
  done: Record<1 | 2 | 3 | 4 | 5, boolean>;
  refresh: () => Promise<void>;
  reloadInspection: () => Promise<void>;
  gotoStage: (stage: number) => Promise<void>;
  selectTable: (table: EvalTable) => Promise<void>;
  selectSpec: (spec: EvalSpec) => Promise<void>;
  selectExecution: (execution: Execution) => Promise<void>;
  startExecution: (execution: Execution) => Promise<void>;
  saveExecutionConfig: (config: Record<string, any>) => Promise<void>;
  saveReportConfig: (config: Record<string, any>) => Promise<void>;
  saveInspectionConfig: (config: { ratio: number; name?: string }) => Promise<void>;
  saveReportPreset: (preset: Omit<ReportPreset, "id" | "created_at">) => Promise<void>;
  deleteReportPreset: (id: string) => Promise<void>;
  selectReport: (report: EvalReport) => Promise<void>;
  generateReport: (report: EvalReport) => Promise<void>;
  removeReport: (id: string) => Promise<void>;
  upsertTable: (table: EvalTable) => void;
  removeTable: (id: string) => void;
  upsertSpec: (spec: EvalSpec) => void;
  removeSpec: (id: string) => void;
  upsertExecution: (execution: Execution) => void;
  removeExecution: (id: string) => void;
  upsertReport: (report: EvalReport) => void;
}

function upsert<T extends { id: string }>(list: T[], item: T): T[] {
  const exists = list.some((x) => x.id === item.id);
  return exists ? list.map((x) => (x.id === item.id ? item : x)) : [item, ...list];
}

export function useEvalWorkflow({
  project,
  onProjectUpdated,
  onToast,
}: {
  project: Project;
  onProjectUpdated: (project: Project) => void;
  onToast: (kind: "info" | "success" | "error", text: string) => void;
}): EvalWorkflowState {
  const [tables, setTables] = useState<EvalTable[]>([]);
  const [specs, setSpecs] = useState<EvalSpec[]>([]);
  const [executions, setExecutions] = useState<Execution[]>([]);
  const [reports, setReports] = useState<EvalReport[]>([]);
  const [inspection, setInspection] = useState<InspectionState | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const workflow: ProjectWorkflow = project.workflow || {};

  const refresh = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [t, s, e, r] = await Promise.all([
        api.evalTables(project.id),
        api.evalSpecs(project.id),
        api.executions(project.id),
        api.evalReports(project.id),
      ]);
      setTables(t);
      setSpecs(s);
      setExecutions(e);
      setReports(r);
    } catch (err: any) {
      setError(err?.message || "加载评测工作流数据失败");
    } finally {
      setLoading(false);
    }
  }, [project.id]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const patchWorkflow = useCallback(
    async (patch: Record<string, any>) => {
      setBusy(true);
      setError(null);
      try {
        const updated = await api.updateProjectWorkflow(project.id, { ...patch, updatedAt: new Date().toISOString() });
        onProjectUpdated(updated);
      } catch (err: any) {
        setError(err?.message || "保存工作流进度失败");
        onToast("error", `保存工作流进度失败：${err?.message || err}`);
      } finally {
        setBusy(false);
      }
    },
    [project.id, onProjectUpdated, onToast],
  );

  const currentTable = useMemo(() => tables.find((t) => t.id === workflow.evalTableId) || null, [tables, workflow.evalTableId]);
  const currentSpec = useMemo(() => specs.find((s) => s.id === workflow.specId) || null, [specs, workflow.specId]);
  const currentExecution = useMemo(() => executions.find((e) => e.id === workflow.executionId) || null, [executions, workflow.executionId]);
  const currentReport = useMemo(() => reports.find((r) => r.id === workflow.reportId) || null, [reports, workflow.reportId]);

  const reloadInspection = useCallback(async () => {
    const eid = workflow.executionId;
    if (!eid) {
      setInspection(null);
      return;
    }
    try {
      const state = await api.inspection(eid);
      setInspection(state.exists ? state : null);
    } catch {
      setInspection(null);
    }
  }, [workflow.executionId]);

  useEffect(() => {
    void reloadInspection();
  }, [reloadInspection]);

  const done: Record<1 | 2 | 3 | 4 | 5, boolean> = {
    1: !!currentTable && currentTable.status === "ready",
    2: !!currentSpec,
    3: !!currentExecution && currentExecution.status === "succeeded",
    4: !!inspection && inspection.meta?.status === "completed",
    5: !!currentReport,
  };

  const gotoStage = useCallback(
    async (stage: number) => {
      await patchWorkflow({ stage: Math.max(workflow.stage || 1, stage) });
    },
    [patchWorkflow, workflow.stage],
  );

  const selectTable = useCallback(
    async (table: EvalTable) => {
      const changed = workflow.evalTableId !== table.id;
      await patchWorkflow({
        evalTableId: table.id,
        ...(changed ? { executionId: null, reportId: null } : {}),
        stage: Math.max(workflow.stage || 1, 1),
      });
    },
    [patchWorkflow, workflow.evalTableId, workflow.stage],
  );

  const selectSpec = useCallback(
    async (spec: EvalSpec) => {
      const changed = workflow.specId !== spec.id;
      await patchWorkflow({
        specId: spec.id,
        ...(changed ? { executionId: null, reportId: null } : {}),
        stage: Math.max(workflow.stage || 1, 2),
      });
    },
    [patchWorkflow, workflow.specId, workflow.stage],
  );

  const selectExecution = useCallback(
    async (execution: Execution) => {
      const keepReport = currentReport && currentReport.execution_id === execution.id;
      await patchWorkflow({
        executionId: execution.id,
        reportId: keepReport ? currentReport!.id : null,
        stage: Math.max(workflow.stage || 1, 3),
      });
    },
    [patchWorkflow, workflow.stage, currentReport],
  );

  const startExecution = useCallback(
    async (execution: Execution) => {
      setExecutions((prev) => upsert(prev, execution));
      await patchWorkflow({ executionId: execution.id, reportId: null, stage: Math.max(workflow.stage || 1, 3) });
    },
    [patchWorkflow, workflow.stage],
  );

  const saveExecutionConfig = useCallback(
    async (config: Record<string, any>) => {
      await patchWorkflow({ executionConfig: config });
    },
    [patchWorkflow],
  );

  const saveReportConfig = useCallback(
    async (config: Record<string, any>) => {
      await patchWorkflow({ reportConfig: config });
    },
    [patchWorkflow],
  );

  const saveInspectionConfig = useCallback(
    async (config: { ratio: number; name?: string }) => {
      await patchWorkflow({ inspectionConfig: config });
    },
    [patchWorkflow],
  );

  const saveReportPreset = useCallback(
    async (preset: Omit<ReportPreset, "id" | "created_at">) => {
      const entry: ReportPreset = {
        ...preset,
        id: `rp_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`,
        created_at: new Date().toISOString(),
      };
      const presets = [entry, ...(workflow.reportPresets || [])].slice(0, 20);
      await patchWorkflow({ reportPresets: presets });
    },
    [patchWorkflow, workflow.reportPresets],
  );

  const deleteReportPreset = useCallback(
    async (id: string) => {
      await patchWorkflow({ reportPresets: (workflow.reportPresets || []).filter((x) => x.id !== id) });
    },
    [patchWorkflow, workflow.reportPresets],
  );

  const selectReport = useCallback(
    async (report: EvalReport) => {
      await patchWorkflow({ reportId: report.id, executionId: report.execution_id, stage: 5 });
    },
    [patchWorkflow],
  );

  const generateReport = useCallback(
    async (report: EvalReport) => {
      setReports((prev) => upsert(prev, report));
      await patchWorkflow({ reportId: report.id, stage: 5 });
    },
    [patchWorkflow],
  );

  const removeReport = useCallback(
    async (id: string) => {
      setReports((prev) => prev.filter((r) => r.id !== id));
      if (workflow.reportId === id) {
        await patchWorkflow({ reportId: null });
      }
    },
    [patchWorkflow, workflow.reportId],
  );

  const upsertTable = useCallback((table: EvalTable) => setTables((prev) => upsert(prev, table)), []);
  const removeTable = useCallback((id: string) => setTables((prev) => prev.filter((t) => t.id !== id)), []);
  const upsertSpec = useCallback((spec: EvalSpec) => setSpecs((prev) => upsert(prev, spec)), []);
  const removeSpec = useCallback((id: string) => setSpecs((prev) => prev.filter((s) => s.id !== id)), []);
  const upsertExecution = useCallback((execution: Execution) => setExecutions((prev) => upsert(prev, execution)), []);
  const removeExecution = useCallback((id: string) => setExecutions((prev) => prev.filter((e) => e.id !== id)), []);
  const upsertReport = useCallback((report: EvalReport) => setReports((prev) => upsert(prev, report)), []);

  return {
    workflow,
    tables,
    specs,
    executions,
    reports,
    loading,
    busy,
    error,
    currentTable,
    currentSpec,
    currentExecution,
    currentReport,
    inspection,
    done,
    refresh,
    reloadInspection,
    gotoStage,
    selectTable,
    selectSpec,
    selectExecution,
    startExecution,
    saveExecutionConfig,
    saveReportConfig,
    saveInspectionConfig,
    saveReportPreset,
    deleteReportPreset,
    selectReport,
    generateReport,
    removeReport,
    upsertTable,
    removeTable,
    upsertSpec,
    removeSpec,
    upsertExecution,
    removeExecution,
    upsertReport,
  };
}