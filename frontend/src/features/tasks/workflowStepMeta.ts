import type { Task } from "../../api/tasks";

export interface WorkflowStepMeta {
  title: string;
  description: string;
  next: string;
  owner: string;
}

const statusMeta: Record<Task["status"], WorkflowStepMeta> = {
  draft: {
    title: "已创建",
    description: "任务草稿已保存，等待提交工作流。",
    next: "提交生成",
    owner: "创建者",
  },
  queued: {
    title: "等待执行",
    description: "任务已进入队列，正在等待 Worker。",
    next: "开始生成",
    owner: "系统",
  },
  running: {
    title: "正在生成",
    description: "系统正在检索资料、生成内容并校验结果。",
    next: "等待生成结果",
    owner: "系统",
  },
  needs_attention: {
    title: "需要人工处理",
    description: "质量检查未通过，需要补充处理意见。",
    next: "提交人工处理意见",
    owner: "任务创建者",
  },
  waiting_answer: {
    title: "等待作答",
    description: "题目已经准备完成，正在等待作答。",
    next: "完成作答",
    owner: "任务创建者",
  },
  waiting_approval: {
    title: "等待审批",
    description: "版本已经生成，等待内容审批。",
    next: "前往审批",
    owner: "任务创建者",
  },
  completed: {
    title: "已完成",
    description: "工作流已经完成，可以查看结果和产物。",
    next: "查看结果",
    owner: "任务创建者",
  },
  failed: {
    title: "执行失败",
    description: "工作流未能完成，保留了可查看的错误信息。",
    next: "返回入口重新创建",
    owner: "任务创建者",
  },
};

const reasonMeta: Partial<
  Record<NonNullable<Task["waiting_reason"]>, WorkflowStepMeta>
> = {
  wrong_book_selection_required: {
    title: "选择错题",
    description: "已完成作答，等待选择要保存的错题。",
    next: "选择错题",
    owner: "学生",
  },
  teacher_confirmation_required: {
    title: "等待教师确认",
    description: "题目准备完成，等待教师确认。",
    next: "确认题目",
    owner: "教师",
  },
  review_approval_required: {
    title: "等待审批",
    description: "复习资料已生成，等待内容审批。",
    next: "前往审批",
    owner: "任务创建者",
  },
};

export function workflowStepMeta(task: Task): WorkflowStepMeta {
  return task.waiting_reason
    ? (reasonMeta[task.waiting_reason] ?? statusMeta[task.status])
    : statusMeta[task.status];
}
