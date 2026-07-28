import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";

import {
  decideApproval,
  getApproval,
  listTasks,
  newIdempotencyKey,
  type Task,
} from "../../api/tasks";
import { Problem } from "../auth/LoginPage";
import {
  requiresContentApproval,
  taskStatusLabel,
  taskTypeLabel,
} from "../tasks/taskMeta";
import { ApprovalReviewPanel } from "./ApprovalReviewPanel";

function ApprovalQueueItem({ task }: { task: Task }) {
  const client = useQueryClient();
  const idempotencyKey = useRef(newIdempotencyKey()).current;
  const approval = useQuery({
    queryKey: ["tasks", task.id, "approval"],
    queryFn: () => getApproval(task.id),
  });
  const decision = useMutation({
    mutationFn: ({
      value,
      feedback,
    }: {
      value: "approved" | "rejected";
      feedback?: string;
    }) =>
      decideApproval(
        task.id,
        approval.data!.version.id,
        value,
        feedback,
        idempotencyKey,
      ),
    onSuccess: async () => {
      client.setQueryData<Task[]>(["tasks"], (rows) =>
        rows?.map((row) =>
          row.id === task.id ? { ...row, status: "queued" } : row,
        ),
      );
      await client.invalidateQueries({ queryKey: ["tasks"] });
    },
  });

  return (
    <section className="approval-queue-item">
      <header className="approval-queue-heading">
        <div>
          <strong>
            {taskTypeLabel(task.task_type)} ·{" "}
            {String(task.input_snapshot?.topic ?? "未命名主题")}
          </strong>
          <span>任务 {task.id.slice(0, 8)}</span>
        </div>
        <span className={`task-status task-status-${task.status}`}>
          {taskStatusLabel(task.status)}
        </span>
      </header>
      {approval.isPending && <p role="status">正在载入当前草稿…</p>}
      {approval.error && <Problem error={approval.error} />}
      {approval.data?.version && (
        <ApprovalReviewPanel
          version={approval.data.version}
          onDecide={(value, feedback) =>
            decision.mutateAsync({ value, feedback })
          }
        />
      )}
    </section>
  );
}

export function ApprovalsPage() {
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });

  if (tasks.isPending) return <p role="status">正在载入审批队列…</p>;
  if (tasks.error) return <Problem error={tasks.error} />;

  const approvals = (tasks.data ?? []).filter(
    (task) => requiresContentApproval(task),
  );

  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1 className="page-title">审批</h1>
          <p className="page-subtitle">
            等待你审阅的版本，批准或要求修改后工作流才会继续。
          </p>
        </div>
      </header>

      {approvals.length === 0 ? (
        <p className="muted">
          当前没有等待审批的版本。生成中的任务完成后会出现在这里。
        </p>
      ) : (
        <div className="approval-queue">
          {approvals.map((task) => (
            <ApprovalQueueItem key={task.id} task={task} />
          ))}
        </div>
      )}
    </section>
  );
}
