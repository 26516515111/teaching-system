import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Brain, Pin, Save, Trash2 } from "lucide-react";
import { useState } from "react";

import { ApiProblem, memoryApi } from "../../api";
import { Empty, Loading, Problem } from "../../components/AsyncState";

export function MemoryPage() {
  const client = useQueryClient(); const profile = useQuery({ queryKey: ["memory", "profile"], queryFn: memoryApi.get });
  const update = useMutation({ mutationFn: ({ key, value, enabled, pinned }: { key: string; value: string; enabled: boolean; pinned: boolean }) => memoryApi.update(key, { value, enabled, pinned }), onSuccess: () => client.invalidateQueries({ queryKey: ["memory", "profile"] }) });
  const remove = useMutation({ mutationFn: memoryApi.remove, onSuccess: () => client.invalidateQueries({ queryKey: ["memory", "profile"] }) });
  if (profile.isPending) return <Loading>正在载入偏好记忆…</Loading>;
  if (profile.error instanceof ApiProblem && profile.error.status === 503) return <div className="page memory-disabled"><header className="page-head"><div><p className="eyebrow">PERSONAL MEMORY</p><h1>偏好记忆</h1><p>这里会保存你主动确认的内容偏好。</p></div><span className="head-count"><Brain />0<small>条记忆</small></span></header><Empty title="偏好记忆尚未启用" detail="当前不会保存长期偏好，也不影响课程、任务和练习功能。管理员启用后，你可以在这里查看和管理记忆。" /></div>;
  if (profile.error) return <Problem error={profile.error} />;
  return <div className="page"><header className="page-head"><div><p className="eyebrow">PERSONAL MEMORY</p><h1>偏好记忆</h1><p>查看并控制系统用于调整生成内容的长期偏好。</p></div><span className="head-count"><Brain />{profile.data?.labels.length ?? 0}<small>条记忆</small></span></header><div className="memory-note"><strong>你始终拥有控制权</strong><p>推断的偏好可以修改、停用或删除；固定的偏好在生成内容时具有更高优先级。</p></div>{profile.data?.labels.length ? <div className="memory-list">{profile.data.labels.map((label) => <MemoryRow key={label.semantic_key} label={label} saving={update.isPending} removing={remove.isPending} onSave={(value, enabled, pinned) => update.mutate({ key: label.semantic_key, value, enabled, pinned })} onRemove={() => remove.mutate(label.semantic_key)} />)}</div> : <Empty title="还没有形成偏好记忆" detail="使用教学工作台并对结果反馈后，系统会逐步形成可管理的偏好。" />}<Problem error={update.error ?? remove.error} /></div>;
}

function MemoryRow({ label, saving, removing, onSave, onRemove }: { label: Awaited<ReturnType<typeof memoryApi.get>>["labels"][number]; saving: boolean; removing: boolean; onSave: (value: string, enabled: boolean, pinned: boolean) => void; onRemove: () => void }) {
  const [value, setValue] = useState(label.value); const [enabled, setEnabled] = useState(label.status === "active"); const [pinned, setPinned] = useState(label.pinned);
  return <article><div className="memory-key"><span>{label.origin === "user_explicit" ? "明确设置" : "系统推断"}</span><strong>{label.semantic_key}</strong><small>权重 {label.preference_weight.toFixed(2)}</small></div><label>偏好内容<textarea rows={3} value={value} onChange={(event) => setValue(event.target.value)} /></label><div className="memory-actions"><label className="switch"><input type="checkbox" checked={enabled} onChange={(event) => setEnabled(event.target.checked)} /><span />{enabled ? "已启用" : "已停用"}</label><button className={pinned ? "secondary active" : "secondary"} onClick={() => setPinned(!pinned)}><Pin size={15} />{pinned ? "已固定" : "固定"}</button><button className="secondary" onClick={() => onSave(value, enabled, pinned)} disabled={saving}><Save size={15} />保存</button><button className="icon-button danger" onClick={onRemove} disabled={removing} aria-label="删除偏好"><Trash2 size={16} /></button></div></article>;
}
