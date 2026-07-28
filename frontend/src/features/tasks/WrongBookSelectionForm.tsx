import { useState } from "react";
import type { Exercise } from "../../api/tasks";

interface Props {
  wrongQuestionIds: string[];
  exercises: Exercise[];
  onSubmit: (
    selection: "all" | "partial" | "none",
    selectedIds: string[],
  ) => Promise<unknown>;
}

export function WrongBookSelectionForm({
  wrongQuestionIds,
  exercises,
  onSubmit,
}: Props) {
  const [selected, setSelected] = useState<string[]>(wrongQuestionIds);
  const [submitting, setSubmitting] = useState(false);
  const labels = new Map(exercises.map((item) => [item.id, item.prompt]));

  async function submit() {
    setSubmitting(true);
    try {
      const selection =
        selected.length === 0
          ? "none"
          : selected.length === wrongQuestionIds.length
            ? "all"
            : "partial";
      await onSubmit(selection, selected);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div>
      <strong>选择要保存的错题</strong>
      <p>本次有 {wrongQuestionIds.length} 道错题可加入错题本。</p>
      <fieldset disabled={submitting}>
        <legend>本次错题</legend>
        {wrongQuestionIds.map((id, index) => (
          <label key={id}>
            <input
              type="checkbox"
              checked={selected.includes(id)}
              onChange={(event) =>
                setSelected((current) =>
                  event.currentTarget.checked
                    ? [...current, id]
                    : current.filter((item) => item !== id),
                )
              }
            />
            {labels.get(id) ?? `错题 ${index + 1}`}
          </label>
        ))}
      </fieldset>
      <button type="button" disabled={submitting} onClick={() => void submit()}>
        {submitting ? "正在保存…" : selected.length ? "保存所选错题" : "不保存并完成"}
      </button>
    </div>
  );
}
