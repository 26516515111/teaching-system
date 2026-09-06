import { useQuery } from "@tanstack/react-query";

import { getTaskHistory } from "../../api/tasks";
import { RollbackDialog } from "./RollbackDialog";

export function CheckpointHistoryPanel({ taskId }: { taskId: string }) {
  const history = useQuery({
    queryKey: ["tasks", taskId, "history"],
    queryFn: () => getTaskHistory(taskId),
  });
  if (history.isPending) return <p role="status">正在载入历史…</p>;
  if (isAgentMemoryDisabled(history.error)) return null;
  if (history.error) return <p role="alert">无法载入历史。</p>;
  return (
    <ol aria-label="任务历史">
      {history.data.items.map((item) => (
        <li key={item.checkpoint_id}>
          <strong>{item.node ?? "工作流状态"}</strong>
          <time dateTime={item.created_at}>{item.created_at}</time>
          <ul>
            {item.state_changes.map((change) => (
              <li key={`${item.checkpoint_id}-${change.field}`}>
                {change.field}
              </li>
            ))}
          </ul>
          <RollbackDialog taskId={taskId} checkpoint={item} />
        </li>
      ))}
    </ol>
  );
}

function isAgentMemoryDisabled(error: unknown): boolean {
  if (typeof error !== "object" || error === null) return false;
  const problem = error as { code?: unknown; detail?: unknown };
  return (
    problem.code === "agent_memory_disabled" ||
    problem.detail === "agent_memory_disabled"
  );
}
