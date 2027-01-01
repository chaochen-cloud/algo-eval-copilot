import type { EvalSpec } from "../types";
import { Modal } from "./ui";

const TYPE_LABEL: Record<string, string> = {
  number: "数值", integer: "整数", boolean: "布尔", string: "文本", enum: "枚举", array: "数组",
};

function fieldDef(f: { key: string; type: string; score_range?: number[]; enum?: string[]; description?: string }) {
  const parts = [TYPE_LABEL[f.type] || f.type];
  if (f.score_range) parts.push(`${f.score_range[0]}–${f.score_range[1]}`);
  if (f.enum?.length) parts.push(f.enum.join("/"));
  return parts.join(" · ");
}

export default function SpecMindMap({ spec, onClose }: { spec: EvalSpec; onClose: () => void }) {
  return (
    <Modal title={`规范思维导图 · ${spec.name}`} onClose={onClose} size="xl">
      <div className="mm-scroll">
        <div className="mm">
          <div className="mm-root">
            <strong>{spec.name}</strong>
            <span>v{spec.version} · {spec.dimensions.length} 维度</span>
            {spec.rules ? <em>{spec.rules}</em> : null}
          </div>
          <div className="mm-branches">
            {spec.dimensions.map((d) => (
              <div className="mm-branch" key={d.id}>
                <div className="mm-dim">
                  <strong>{d.id}</strong>
                  <span>{d.name}</span>
                  {d.rules ? <em>{d.rules}</em> : null}
                </div>
                <div className="mm-fields">
                  {d.fields.map((f) => (
                    <div className="mm-field" key={f.key}>
                      <strong>{f.key}</strong>
                      <span className="mm-type">{fieldDef(f)}</span>
                      {f.description ? <em>{f.description}</em> : null}
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </Modal>
  );
}