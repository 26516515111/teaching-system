import { useState, type FormEvent } from "react";
import { Problem } from "../auth/LoginPage";

const suggestions = {
  regenerate: "请重新生成并修正已发现的问题。",
  equations: "请保留公式并重新生成。",
  citations: "请核对引用来源后重新生成。",
  structure: "请调整内容结构与表达后重新生成。",
  missing: "请补充缺失内容后重新生成。",
} as const;
type Suggestion = keyof typeof suggestions | "custom";

interface Props {
  onSubmit: (feedback: string) => Promise<unknown>;
}

export function ManualReviewForm({ onSubmit }: Props) {
  const [suggestion, setSuggestion] = useState<Suggestion>("regenerate");
  const [customFeedback, setCustomFeedback] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  async function submit(event: FormEvent) {
    event.preventDefault();
    const normalized =
      suggestion === "custom"
        ? customFeedback.trim()
        : suggestions[suggestion];
    if (!normalized || pending) return;
    setPending(true);
    setError(null);
    try {
      await onSubmit(normalized);
    } catch (caught) {
      setError(caught instanceof Error ? caught : new Error("提交失败"));
    } finally {
      setPending(false);
    }
  }

  return (
    <form className="manual-review-form" onSubmit={submit}>
      <label htmlFor="manual-review-suggestion">处理建议</label>
      <select
        id="manual-review-suggestion"
        value={suggestion}
        onChange={(event) => setSuggestion(event.target.value as Suggestion)}
        disabled={pending}
      >
        <option value="regenerate">重新生成并修正问题</option>
        <option value="equations">保留公式并重新生成</option>
        <option value="citations">核对引用来源后重新生成</option>
        <option value="structure">调整内容结构与表达</option>
        <option value="missing">补充缺失内容</option>
        <option value="custom">自定义意见</option>
      </select>
      {suggestion === "custom" && (
        <label className="compact-feedback-field">
          补充说明
          <textarea
            aria-label="补充说明"
            value={customFeedback}
            onChange={(event) => setCustomFeedback(event.target.value)}
            required
            maxLength={4000}
            rows={2}
            disabled={pending}
          />
        </label>
      )}
      {error && <Problem error={error} />}
      <button
        type="submit"
        disabled={pending || (suggestion === "custom" && !customFeedback.trim())}
      >
        {pending ? "正在提交…" : "提交并恢复任务"}
      </button>
    </form>
  );
}
