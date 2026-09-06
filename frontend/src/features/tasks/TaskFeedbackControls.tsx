import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { newIdempotencyKey, submitTaskFeedback } from "../../api/tasks";

export function TaskFeedbackControls({ taskId }: { taskId: string }) {
  const [submitted, setSubmitted] = useState(false);
  const mutation = useMutation({
    mutationFn: (rating: "positive" | "negative") =>
      submitTaskFeedback(taskId, rating, newIdempotencyKey()),
    onSuccess: () => setSubmitted(true),
  });
  if (submitted) return <p role="status">已记录你的评价</p>;
  return (
    <div aria-label="任务评价">
      <button disabled={mutation.isPending} onClick={() => mutation.mutate("positive")}>点赞</button>
      <button disabled={mutation.isPending} onClick={() => mutation.mutate("negative")}>点踩</button>
      {mutation.isError && <p role="alert">评价提交失败，请重试。</p>}
    </div>
  );
}
