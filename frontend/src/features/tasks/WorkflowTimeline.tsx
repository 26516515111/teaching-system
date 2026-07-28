import { CheckCircle2, Circle, LoaderCircle } from "lucide-react";
import type { TaskStatus } from "../../api/tasks";
const labels: Partial<Record<TaskStatus, string>> = {
  queued: "已排队",
  running: "正在生成",
  waiting_answer: "等待作答",
  waiting_approval: "等待审批",
  completed: "已完成",
  failed: "执行失败",
  needs_attention: "需要处理",
};
export function WorkflowTimeline({ status }: { status: TaskStatus }) {
  const active = labels[status] ?? status;
  return (
    <section aria-label="工作流时间线" className="task-pane">
      <h2>工作流</h2>
      <ol className="workflow-timeline">
        <li>
          <CheckCircle2 size={18} aria-hidden="true" />
          任务已创建
        </li>
        <li aria-current="step">
          {status === "queued" || status === "running" ? (
            <LoaderCircle size={18} aria-hidden="true" />
          ) : (
            <Circle size={18} aria-hidden="true" />
          )}
          {active}
        </li>
        {status === "completed" && (
          <li>
            <CheckCircle2 size={18} aria-hidden="true" />
            结果已就绪
          </li>
        )}
      </ol>
    </section>
  );
}
