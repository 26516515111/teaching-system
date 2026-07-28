import { useState, type FormEvent } from "react";
import type { Exercise } from "../../api/tasks";

interface Props {
  exercises: Exercise[];
  onSubmit: (
    answers: Array<{ exercise_id: string; answer: string }>,
  ) => Promise<unknown>;
}

export function ExerciseForm({ exercises, onSubmit }: Props) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [submitted, setSubmitted] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string>();
  const answeredCount = exercises.filter((exercise) =>
    answers[exercise.id]?.trim(),
  ).length;
  async function submit(event: FormEvent) {
    event.preventDefault();
    if (pending || submitted) return;
    const payload = exercises.map((exercise) => ({
      exercise_id: exercise.id,
      answer: answers[exercise.id]?.trim() ?? "",
    }));
    if (payload.some((item) => !item.answer)) {
      setError("请完成所有题目后再提交。");
      return;
    }
    setPending(true);
    setError(undefined);
    try {
      await onSubmit(payload);
      setSubmitted(true);
    } catch {
      setError("答案提交失败，请保留当前内容并重试。");
    } finally {
      setPending(false);
    }
  }
  return (
    <form onSubmit={submit} className="exercise-form">
      {exercises.map((exercise, index) => (
        <fieldset key={exercise.id} disabled={pending || submitted}>
          <legend>
            {index + 1}. {exercise.prompt}（{exercise.max_score} 分）
          </legend>
          {exercise.exercise_type === "objective" && exercise.options ? (
            exercise.options.map((option) => (
              <label key={option}>
                <input
                  type="radio"
                  name={exercise.id}
                  aria-label={option}
                  value={option}
                  checked={answers[exercise.id] === option}
                  onChange={() =>
                    setAnswers((old) => ({ ...old, [exercise.id]: option }))
                  }
                />{" "}
                {option}
              </label>
            ))
          ) : (
            <textarea
              aria-label={exercise.prompt}
              value={answers[exercise.id] ?? ""}
              onChange={(event) =>
                setAnswers((old) => ({
                  ...old,
                  [exercise.id]: event.target.value,
                }))
              }
            />
          )}
        </fieldset>
      ))}
      {error && <p role="alert">{error}</p>}
      {submitted && <p role="status">答案已提交，正在评分。</p>}
      <div className="answer-submit-bar">
        <div className="answer-progress">
          <span className="answer-progress-label">
            <span>作答进度</span>
            <span aria-hidden="true">
              {answeredCount}/{exercises.length}
            </span>
          </span>
          <span
            className="progress-track progress-track-sm"
            role="progressbar"
            aria-label="作答进度"
            aria-valuemin={0}
            aria-valuemax={exercises.length}
            aria-valuenow={answeredCount}
          >
            <span
              className="progress-fill"
              style={{
                transform: `scaleX(${exercises.length ? answeredCount / exercises.length : 0})`,
              }}
            />
          </span>
        </div>
        <button type="submit" disabled={pending || submitted}>
          {pending ? "正在提交…" : "提交答案"}
        </button>
      </div>
    </form>
  );
}
