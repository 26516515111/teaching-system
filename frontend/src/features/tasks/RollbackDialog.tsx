import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { newIdempotencyKey, requestRollback, type CheckpointReviewItem } from "../../api/tasks";

export function RollbackDialog({ taskId, checkpoint }: { taskId: string; checkpoint: CheckpointReviewItem }) {
  const [reason, setReason] = useState("");
  const mutation = useMutation({
    mutationFn: () => requestRollback(taskId, {
      checkpoint_id: checkpoint.checkpoint_id,
      mode: "patch",
      input_patch: {},
      reason,
    }, newIdempotencyKey()),
  });
  return (
    <form onSubmit={(event) => { event.preventDefault(); mutation.mutate(); }}>
      <label>回滚原因<input value={reason} onChange={(event) => setReason(event.target.value)} /></label>
      <button type="submit" disabled={!checkpoint.restorable || mutation.isPending}>回滚到此处</button>
      {!checkpoint.restorable && <p>该记录不是完整工作流恢复点</p>}
    </form>
  );
}
