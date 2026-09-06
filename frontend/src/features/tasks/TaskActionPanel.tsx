import type { Task } from "../../api/tasks";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { ExerciseForm } from "../assessment/ExerciseForm";
import { ManualReviewForm } from "./ManualReviewForm";
import { WrongBookSelectionForm } from "./WrongBookSelectionForm";
import { currentActionLabel, requiresAnswers } from "./taskMeta";

const issueLabels: Record<string, string> = {
  objectives_not_covered: "课程目标未被各章节充分覆盖",
  citations_unresolved: "存在缺失或无法解析的引用",
  lesson_section_without_slide: "部分课程章节没有对应幻灯片",
  slide_section_unknown: "部分幻灯片指向不存在的课程章节",
  slide_notes_missing: "部分幻灯片缺少讲者备注",
  lesson_section_body_insufficient: "部分 Word 教案章节内容过短",
  slide_bullet_count_exceeded: "部分 PPT 幻灯片要点超过 5 条",
  slide_bullet_too_long: "部分 PPT 要点超过 80 个字符",
};

interface Props {
  task: Task;
  onAnswers: Parameters<typeof ExerciseForm>[0]["onSubmit"];
  onManualReview: Parameters<typeof ManualReviewForm>[0]["onSubmit"];
  onWrongBookSelection: Parameters<
    typeof WrongBookSelectionForm
  >[0]["onSubmit"];
  manualReviewRequested?: boolean;
}
export function TaskActionPanel({
  task,
  onAnswers,
  onManualReview,
  onWrongBookSelection,
  manualReviewRequested = false,
}: Props) {
  let content: ReactNode;
  if (task.status === "queued")
    content = (
      <p role="status">
        {manualReviewRequested
          ? "已提交人工检查意见，正在重新调用 LLM 生成草稿。"
          : task.error || "任务已进入队列，请稍候。"}
      </p>
    );
  else if (task.status === "running")
    content = <p role="status">正在生成，请保持页面打开。</p>;
  else if (requiresAnswers(task))
    content = task.result?.exercises?.length ? (
      <ExerciseForm exercises={task.result.exercises} onSubmit={onAnswers} />
    ) : (
      <p role="status">题目正在准备，请稍后刷新。</p>
    );
  else if (
    task.status === "waiting_approval" &&
    task.waiting_reason !== "wrong_book_selection_required"
  )
    content = (
      <div>
        <p>版本已生成，审批操作仅在审批队列中进行。</p>
        <Link to="/approvals">前往审批</Link>
      </div>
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
      <div>
        <div role="alert" className="attention-detail">
          <strong>任务需要处理</strong>
          {task.attention ? (
            <>
              <p className="attention-stage">
                当前处理：{task.attention.stage}
              </p>
              <p>已调用 LLM：{task.attention.llm_invoked ? "是" : "否"}</p>
              <p>草稿生成轮次：{task.attention.llm_attempts}</p>
              <p>{task.attention.summary}</p>
              {task.attention.quality_issues.length > 0 && (
                <ul>
                  {task.attention.quality_issues.map((issue) => (
                    <li key={issue}>{issueLabels[issue] ?? issue}</li>
                  ))}
                </ul>
              )}
            </>
          ) : (
            <p>{task.error || "工作流需要人工检查后才能继续。"}</p>
          )}
        </div>
        <ManualReviewForm onSubmit={onManualReview} />
      </div>
    );
  else if (task.waiting_reason === "wrong_book_selection_required")
    content = (
      <WrongBookSelectionForm
        wrongQuestionIds={task.action_context?.wrong_question_ids ?? []}
        exercises={task.result?.exercises ?? []}
        onSubmit={onWrongBookSelection}
      />
    );
  else if (task.waiting_reason === "teacher_confirmation_required")
    content = (
      <div role="status">
        <strong>确认教师题目</strong>
        <p>教师确认提交接口尚未开放，题目尚未发送给学生。</p>
      </div>
    );
  else if (task.status === "waiting_answer")
    content = (
      <p role="alert">
        任务正在等待操作，但服务端没有返回可识别的操作能力。请刷新后重试。
      </p>
    );
  else content = <p role="status">任务正在准备。</p>;
  return (
    <section aria-label="当前操作" className="task-pane">
      <h2>{currentActionLabel(task) ?? "当前操作"}</h2>
      {content}
    </section>
  );
}
