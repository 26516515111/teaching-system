import type { ContentVersion, Task } from "../../api/tasks";
import type { ReactNode } from "react";
import { ExerciseForm } from "../assessment/ExerciseForm";
import { ApprovalForm } from "../approval/ApprovalForm";

interface Props {
  task: Task;
  version?: ContentVersion;
  onAnswers: Parameters<typeof ExerciseForm>[0]["onSubmit"];
  onApproval: Parameters<typeof ApprovalForm>[0]["onDecide"];
}
export function TaskActionPanel({
  task,
  version,
  onAnswers,
  onApproval,
}: Props) {
  let content: ReactNode;
  if (task.status === "queued")
    content = <p role="status">任务已进入队列，请稍候。</p>;
  else if (task.status === "running")
    content = <p role="status">正在生成，请保持页面打开。</p>;
  else if (task.status === "waiting_answer")
    content = task.result?.exercises?.length ? (
      <ExerciseForm exercises={task.result.exercises} onSubmit={onAnswers} />
    ) : (
      <p role="alert">题目读取接口尚未提供，暂时无法安全作答。请稍后刷新。</p>
    );
  else if (task.status === "waiting_approval")
    content = version ? (
      <ApprovalForm versionId={version.id} onDecide={onApproval} />
    ) : (
      <p role="status">正在载入待审批版本…</p>
    );
  else if (task.status === "completed")
    content = <p>任务已完成，可在中栏查看结果和下载产物。</p>;
  else if (task.status === "failed")
    content = (
      <div role="alert">
        <strong>任务执行失败</strong>
        <p>{task.error || "系统未提供错误详情。"}</p>
        <p>内容已保留，请稍后返回课程重新创建任务。</p>
      </div>
    );
  else if (task.status === "needs_attention")
    content = (
      <div role="alert">
        <strong>任务需要处理</strong>
        <p>{task.error || "工作流需要人工检查后才能继续。"}</p>
        <p>请保存当前页面并联系课程教师。</p>
      </div>
    );
  else content = <p role="status">任务正在准备。</p>;
  return (
    <section aria-label="当前操作" className="task-pane">
      <h2>当前操作</h2>
      {content}
    </section>
  );
}
