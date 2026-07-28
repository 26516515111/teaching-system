import type { TaskStatus } from "../../api/tasks";

interface Step {
  percent: number;
  label: string;
  tone: "neutral" | "info" | "warning" | "success" | "danger";
  active: boolean;
}

const steps: Record<TaskStatus, Step> = {
  draft: { percent: 10, label: "草稿", tone: "neutral", active: false },
  queued: { percent: 30, label: "排队中", tone: "info", active: true },
  running: { percent: 55, label: "正在生成", tone: "info", active: true },
  waiting_answer: {
    percent: 80,
    label: "等待作答",
    tone: "warning",
    active: false,
  },
  waiting_approval: {
    percent: 80,
    label: "等待审批",
    tone: "warning",
    active: false,
  },
  completed: {
    percent: 100,
    label: "已完成",
    tone: "success",
    active: false,
  },
  failed: { percent: 100, label: "执行失败", tone: "danger", active: false },
  needs_attention: {
    percent: 65,
    label: "需要处理",
    tone: "warning",
    active: false,
  },
};

export function TaskProgress({ status }: { status: TaskStatus }) {
  const step = steps[status];
  return (
    <div className={`task-progress task-progress-${step.tone}`}>
      <div className="task-progress-meta">
        <span>任务进度</span>
        <span aria-hidden="true">{step.percent}%</span>
      </div>
      <div
        className="progress-track"
        role="progressbar"
        aria-label="任务进度"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={step.percent}
      >
        <div
          className="progress-fill"
          style={{ transform: `scaleX(${step.percent / 100})` }}
        />
        {step.active && <div className="progress-shimmer" />}
      </div>
    </div>
  );
}
