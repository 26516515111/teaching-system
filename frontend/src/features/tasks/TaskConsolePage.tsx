import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { Link, useParams } from "react-router-dom";
import {
  decideApproval,
  getApproval,
  getTask,
  newIdempotencyKey,
  submitAttempt,
} from "../../api/tasks";
import { Problem } from "../auth/LoginPage";
import { ScoreSummary } from "../assessment/ScoreSummary";
import { VersionPreview } from "../approval/VersionPreview";
import { ArtifactList } from "./ArtifactList";
import { TaskActionPanel } from "./TaskActionPanel";
import { useTaskEvents } from "./useTaskEvents";
import { WorkflowTimeline } from "./WorkflowTimeline";

export function TaskConsolePage() {
  const { taskId = "" } = useParams();
  const client = useQueryClient();
  const task = useQuery({
    queryKey: ["tasks", taskId],
    queryFn: () => getTask(taskId),
    enabled: Boolean(taskId),
  });
  useTaskEvents(taskId, Boolean(taskId));
  const approval = useQuery({
    queryKey: ["tasks", taskId, "approval"],
    queryFn: () => getApproval(taskId),
    enabled: task.data?.status === "waiting_approval",
  });
  const attemptKey = useRef(newIdempotencyKey()).current;
  const approvalKey = useRef(newIdempotencyKey()).current;
  const attempt = useMutation({
    mutationFn: (answers: Array<{ exercise_id: string; answer: string }>) =>
      submitAttempt(taskId, answers, attemptKey),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["tasks", taskId] });
    },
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
        taskId,
        approval.data!.version.id,
        value,
        feedback,
        approvalKey,
      ),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["tasks", taskId] });
    },
  });
  if (task.isPending) return <p role="status">正在载入任务…</p>;
  if (task.error) return <Problem error={task.error} />;
  if (!task.data) return <p role="alert">任务不存在。</p>;
  const version = approval.data?.version ?? task.data.result?.version;
  return (
    <section>
      <Link
        to={
          task.data.course_id ? `/courses/${task.data.course_id}` : "/courses"
        }
      >
        返回课程
      </Link>
      <div className="task-heading">
        <div>
          <h1>
            {task.data.task_type === "teacher_prep"
              ? "备课工作流"
              : "复习工作流"}
          </h1>
          <p>任务 {task.data.id.slice(0, 8)}</p>
        </div>
        <span className={`task-status task-status-${task.data.status}`}>
          {statusLabel(task.data.status)}
        </span>
      </div>
      <div aria-label="工作流控制台" className="task-console-grid">
        <WorkflowTimeline status={task.data.status} />
        <section aria-label="版本与结果预览" className="task-pane task-preview">
          <h2>版本与结果</h2>
          {approval.error && <Problem error={approval.error} />}
          {version ? (
            <VersionPreview version={version} />
          ) : (
            <p>
              {task.data.status === "completed"
                ? "后端尚未提供已完成版本读取接口。"
                : "结果将在工作流生成后显示。"}
            </p>
          )}
          {task.data.result?.score && (
            <ScoreSummary score={task.data.result.score} />
          )}
          {task.data.result?.artifacts?.length ? (
            <ArtifactList artifacts={task.data.result.artifacts} />
          ) : task.data.status === "completed" ? (
            <p>后端尚未提供产物列表接口。</p>
          ) : null}
        </section>
        <TaskActionPanel
          task={task.data}
          version={approval.data?.version}
          onAnswers={(answers) => attempt.mutateAsync(answers)}
          onApproval={(value, feedback) =>
            decision.mutateAsync({ value, feedback })
          }
        />
      </div>
    </section>
  );
}
function statusLabel(status: string) {
  return (
    (
      {
        draft: "草稿",
        queued: "排队中",
        running: "生成中",
        waiting_answer: "等待作答",
        waiting_approval: "等待审批",
        completed: "已完成",
        failed: "失败",
        needs_attention: "需要处理",
      } as Record<string, string>
    )[status] ?? status
  );
}
