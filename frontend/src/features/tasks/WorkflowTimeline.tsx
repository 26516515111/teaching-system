import { CheckCircle2, Circle, LoaderCircle } from "lucide-react";

import type { Task } from "../../api/tasks";

const stages = [
  { id: "created", label: "创建" },
  { id: "generating", label: "生成" },
  { id: "manual", label: "人工处理" },
  { id: "answering", label: "作答" },
  { id: "approval", label: "审批" },
  { id: "completed", label: "完成" },
] as const;

type StageId = (typeof stages)[number]["id"];

function stageFor(task: Task): StageId {
  switch (task.status) {
    case "draft":
      return "created";
    case "queued":
    case "running":
      return "generating";
    case "needs_attention":
      return "manual";
    case "waiting_answer":
      return "answering";
    case "waiting_approval":
      return "approval";
    default:
      return "completed";
  }
}

function branchFor(task: Task): "manual" | "answer" | "approval" | "direct" {
  if (task.status === "needs_attention") return "manual";
  if (task.status === "waiting_answer") return "answer";
  if (task.status === "waiting_approval") return "approval";
  return "direct";
}

export function WorkflowTimeline({ task }: { task: Task }) {
  const activeId = stageFor(task);
  const active = stages.findIndex((stage) => stage.id === activeId);
  const isWorking = task.status === "queued" || task.status === "running";
  const branch = branchFor(task);
  return (
    <section aria-label="工作流时间线" className="task-pane">
      <h2>工作流</h2>
      <ol className="workflow-timeline" data-branch={branch}>
        {stages.map((stage, index) => {
          const current = index === active;
          const isOptional =
            (stage.id === "manual" && branch !== "manual") ||
            (stage.id === "answering" && branch !== "answer") ||
            (stage.id === "approval" && branch !== "approval");
          const complete =
            !isOptional && (index < active || task.status === "completed");
          return (
            <li
              key={stage.id}
              aria-current={current ? "step" : undefined}
              aria-label={isOptional ? `${stage.label}（按需）` : stage.label}
              data-stage={stage.id}
              data-optional={isOptional || undefined}
            >
              {complete ? (
                <CheckCircle2 size={18} aria-hidden="true" />
              ) : current && isWorking ? (
                <LoaderCircle size={18} aria-hidden="true" />
              ) : (
                <Circle size={18} aria-hidden="true" />
              )}
              {stage.label}
              {isOptional && <span className="sr-only">（按需）</span>}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
