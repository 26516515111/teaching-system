import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useOutletContext } from "react-router-dom";

import {
  decideApproval,
  getApproval,
  getTask,
  listTasks,
  newIdempotencyKey,
  publishTeacherExercise,
  type Task,
} from "../../api/tasks";
import type { AppOutletContext } from "../../app/AppShell";
import { Problem } from "../auth/LoginPage";
import {
  requiresContentApproval,
  taskStatusLabel,
  taskTopic,
  taskTypeLabel,
} from "../tasks/taskMeta";
import { ExerciseSetPreview } from "../tasks/ExerciseSetPreview";
import { ApprovalReviewPanel } from "./ApprovalReviewPanel";

function ApprovalQueueItem({
  task,
  onSubmitted,
}: {
  task: Task;
  onSubmitted: () => void;
}) {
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
    onSuccess: () => {
      client.setQueryData<Task[]>(["tasks"], (rows) =>
        rows?.map((row) =>
          row.id === task.id
            ? {
                ...row,
                status: "queued",
                waiting_reason: null,
                action_context: null,
                error: null,
              }
            : row,
        ),
      );
      client.removeQueries({ queryKey: ["tasks", task.id] });
      client.removeQueries({ queryKey: ["tasks", task.id, "approval"] });
      onSubmitted();
    },
  });
  const version = approval.data?.version;
  const qualityIssues = task.attention?.quality_issues ?? [];
  const qualityStatus =
    task.status === "needs_attention" || qualityIssues.length > 0
      ? "需要人工处理"
      : "已完成校验，等待审批";
  return (
    <section className="approval-queue-item">
      <header className="approval-queue-heading">
        <div>
          <strong>
            {taskTypeLabel(task.task_type)} ·{" "}
            {taskTopic(task)}
          </strong>
          <span>任务 {task.id.slice(0, 8)}</span>
        </div>
        <span className={`task-status task-status-${task.status}`}>
          {taskStatusLabel(task.status)}
        </span>
      </header>
      <p>
        <Link to={`/tasks/${task.id}`}>查看任务详情</Link>
      </p>
      <section aria-label="质量校验">
        <strong>质量校验：{qualityStatus}</strong>
        {qualityIssues.length > 0 && (
          <ul>
            {qualityIssues.map((issue) => (
              <li key={issue}>{issue}</li>
            ))}
          </ul>
        )}
      </section>
      {approval.isPending && <p role="status">正在载入当前草稿…</p>}
      {approval.error && <Problem error={approval.error} />}
      {version && (
        <>
          <p className="muted">
            版本 {version.version_number} · 生成于{" "}
            {new Date(version.created_at).toLocaleString()}
          </p>
          <ApprovalReviewPanel
            version={version}
            onDecide={(value, feedback) =>
              decision.mutateAsync({ value, feedback })
            }
          />
        </>
      )}
    </section>
  );
}

function ExercisePublicationQueueItem({
  task,
  onPublished,
}: {
  task: Task;
  onPublished: (assignedCount: number) => void;
}) {
  const client = useQueryClient();
  const idempotencyKey = useRef(newIdempotencyKey()).current;
  const detail = useQuery({
    queryKey: ["tasks", task.id],
    queryFn: () => getTask(task.id),
  });
  const publication = useMutation({
    mutationFn: () => publishTeacherExercise(task.id, idempotencyKey),
    onSuccess: (result) => {
      client.setQueryData<Task[]>(["tasks"], (rows) =>
        rows?.map((row) =>
          row.id === task.id
            ? {
                ...row,
                status: "completed",
                waiting_reason: null,
                action_context: null,
                error: null,
              }
            : row,
        ),
      );
      client.removeQueries({ queryKey: ["tasks", task.id] });
      onPublished(result.assigned_count);
    },
  });
  const exercises = detail.data?.result?.exercises ?? [];
  const topic = String(
    taskTopic(task, "教师题目"),
  );
  const confirmPublication = () => {
    if (!window.confirm(`确认将“${topic}”发布给课程中的所有学生吗？`)) {
      return;
    }
    publication.mutate();
  };

  return (
    <section className="approval-queue-item">
      <header className="approval-queue-heading">
        <div>
          <strong>{taskTypeLabel(task.task_type)} · {topic}</strong>
          <span>任务 {task.id.slice(0, 8)}</span>
        </div>
        <span className={`task-status task-status-${task.status}`}>
          {taskStatusLabel(task.status)}
        </span>
      </header>
      <p>
        <Link to={`/tasks/${task.id}`}>查看任务详情</Link>
      </p>
      {detail.isPending && <p role="status">正在载入生成题目…</p>}
      {detail.error && <Problem error={detail.error} />}
      {exercises.length > 0 && <ExerciseSetPreview exercises={exercises} />}
      {publication.error && <Problem error={publication.error} />}
      <button
        type="button"
        disabled={detail.isPending || exercises.length === 0 || publication.isPending}
        onClick={confirmPublication}
      >
        {publication.isPending ? "正在发布…" : "发布给学生"}
      </button>
    </section>
  );
}

export function ApprovalsPage() {
  const { user } = useOutletContext<AppOutletContext>();
  const [statusMessage, setStatusMessage] = useState("");
  const tasks = useQuery({ queryKey: ["tasks"], queryFn: listTasks });
  if (tasks.isPending) return <p role="status">正在载入审批队列…</p>;
  if (tasks.error) return <Problem error={tasks.error} />;
  const approvals = (tasks.data ?? []).filter(
    (task) =>
      task.owner_id === user.id &&
      task.owner_role === user.role &&
      requiresContentApproval(task),
  );
  const roleDescription =
    user.role === "teacher"
      ? "待你确认的备课、教案与题目。"
      : "待你确认的复习资料版本。";
  return (
    <section className="workspace-page">
      <header className="workspace-heading">
        <div>
          <h1 className="page-title">审批</h1>
          <p className="page-subtitle">
            {roleDescription} 批准或要求修改后工作流才会继续。
          </p>
        </div>
      </header>
      <p aria-live="polite" role="status">
        {statusMessage}
      </p>
      {approvals.length === 0 ? (
        <p className="muted">当前没有等待审批的版本。</p>
      ) : (
        <div className="approval-queue">
          {approvals.map((task) => (
            task.waiting_reason === "teacher_confirmation_required" ? (
              <ExercisePublicationQueueItem
                key={task.id}
                task={task}
                onPublished={(assignedCount) =>
                  setStatusMessage(`题目已发布给 ${assignedCount} 名学生。`)
                }
              />
            ) : (
              <ApprovalQueueItem
                key={task.id}
                task={task}
                onSubmitted={() =>
                  setStatusMessage("已提交，工作流继续生成/完成。")
                }
              />
            )
          ))}
        </div>
      )}
    </section>
  );
}
