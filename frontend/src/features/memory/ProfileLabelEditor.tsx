export interface ProfileLabelView {
  semantic_key: string;
  value: string;
  origin: "user_explicit" | "inferred";
  status: "active" | "disabled";
  pinned: boolean;
  preference_weight: number;
  last_confirmed_at?: string | null;
}

export function ProfileLabelEditor({ label, onSave, onDelete }: {
  label: ProfileLabelView;
  onSave: (edit: { value: string; enabled: boolean; pinned: boolean }) => void;
  onDelete: () => void;
}) {
  return <form onSubmit={(event) => {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    onSave({ value: String(data.get("value") ?? ""), enabled: label.status === "active", pinned: data.get("pinned") === "on" });
  }}>
    <dl>
      <dt>来源</dt><dd>{label.origin === "user_explicit" ? "用户设置" : "系统推断"}</dd>
      <dt>影响强度</dt><dd>{Math.round(label.preference_weight * 100)}%</dd>
      <dt>最近确认</dt><dd>{label.last_confirmed_at ?? "尚未确认"}</dd>
      <dt>状态</dt><dd>{label.status === "active" ? "已启用" : "已禁用"}</dd>
    </dl>
    <label>偏好值<input name="value" defaultValue={label.value} /></label>
    <label><input name="pinned" type="checkbox" defaultChecked={label.pinned} />锁定</label>
    <button type="submit">保存</button>
    <button type="button" onClick={onDelete}>删除</button>
  </form>;
}
