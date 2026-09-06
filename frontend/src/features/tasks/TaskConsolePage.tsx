import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";

import {
  getTask,
  newIdempotencyKey,
  resumeTask,
  submitAttempt,
  submitWrongBookSelection,
  type Task,
} from "../../api/tasks";
import { isAndroidApp } from "../../platform/mobile";
import { ContentPreview, VersionPreview } from "../approval/VersionPreview";
import { ExerciseForm } from "../assessment/ExerciseForm";
import { ScoreSummary } from "../assessment/ScoreSummary";
import { Problem } from "../auth/LoginPage";
import { ArtifactList } from "./ArtifactList";
import { ExerciseSetPreview } from "./ExerciseSetPreview";
import { TaskActionPanel } from "./TaskActionPanel";
import { TaskFeedbackControls } from "./TaskFeedbackControls";
import { CheckpointHistoryPanel } from "./CheckpointHistoryPanel";
import { TaskProgress } from "./TaskProgress";
import {
  currentActionLabel,
  requiresAnswers,
  taskStatusLabel,
  taskWorkflowTitle,
} from "./taskMeta";
import { useTaskEvents } from "./useTaskEvents";
import { WorkflowStepNotice } from "./WorkflowStepNotice";
import { WorkflowTimeline } from "./WorkflowTimeline";

export function TaskConsolePage() {
  const { taskId = "" } = useParams();
  const client = useQueryClient();
  const [manualReviewRequested, setManualReviewRequested] = useState(false);
  const task = useQuery({
    queryKey: ["tasks", taskId],
    queryFn: () => getTask(taskId),
    enabled: Boolean(taskId),
    refetchInterval: (query) => {
      if (!isAndroidApp) return false;
      const status = query.state.data?.status;
      return status === "queued" || status === "running" ? 3_000 : false;
    },
  });
  useTaskEvents(taskId, Boolean(taskId));
  const attemptKey = useRef(newIdempotencyKey()).current;
  const manualReviewKey = useRef(newIdempotencyKey());
  const wrongBookKey = useRef(newIdempotencyKey());
  const attempt = useMutation({
    mutationFn: (answers: Array<{ exercise_id: string; answer: string }>) =>
      submitAttempt(taskId, answers, attemptKey),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["tasks", taskId] });
    },
  });
  const manualReview = useMutation({
    mutationFn: (feedback: string) =>
      resumeTask(taskId, feedback, manualReviewKey.current),
    onSuccess: async () => {
      setManualReviewRequested(true);
      manualReviewKey.current = newIdempotencyKey();
      client.setQueryData<Task>(["tasks", taskId], (current) =>
        current
          ? {
              ...current,
              status: "queued",
              error: "已提交人工检查意见，正在重新调用 LLM 生成草稿。",
              attention: null,
            }
          : current,
      );
      await client.invalidateQueries({ queryKey: ["tasks"] });
      await client.invalidateQueries({ queryKey: ["tasks", taskId] });
    },
  });
  const wrongBookSelection = useMutation({
    mutationFn: ({
      selection,
      selectedIds,
    }: {
      selection: "all" | "partial" | "none";
      selectedIds: string[];
    }) =>
      submitWrongBookSelection(
        taskId,
        selection,
        selectedIds,
        wrongBookKey.current,
      ),
    onSuccess: async () => {
      wrongBookKey.current = newIdempotencyKey();
      client.setQueryData<Task>(["tasks", taskId], (current) =>
        current
          ? { ...current, status: "queued", waiting_reason: null }
          : current,
      );
      await client.invalidateQueries({ queryKey: ["tasks", taskId] });
    },
  });

  if (task.isPending) return <p role="status">正在载入任务…</p>;
  if (task.error) return <Problem error={task.error} />;
  if (!task.data) return <p role="alert">任务不存在。</p>;

  const version = task.data.result?.version;
  const heading = (
    <>
      <Link
        to={
          task.data.course_id ? `/courses/${task.data.course_id}` : "/courses"
        }
      >
        返回课程
      </Link>
      <div className="task-heading">
        <div>
          <h1>{taskWorkflowTitle(task.data.task_type)}</h1>
          <p>任务 {task.data.id.slice(0, 8)}</p>
        </div>
        <span className={`task-status task-status-${task.data.status}`}>
          {taskStatusLabel(task.data.status)}
        </span>
      </div>
      {currentActionLabel(task.data) && (
        <p className="task-current-action">
          <span>当前操作</span>
          <strong>{currentActionLabel(task.data)}</strong>
        </p>
      )}
      <TaskProgress status={task.data.status} />
      <WorkflowStepNotice task={task.data} />
    </>
  );

  if (requiresAnswers(task.data) && task.data.result?.exercises?.length) {
    return (
      <section>
        {heading}
        <div className="answer-focus">
          <ExerciseForm
            exercises={task.data.result.exercises}
            onSubmit={(answers) => attempt.mutateAsync(answers)}
          />
        </div>
      </section>
    );
  }

  return (
    <section>
      {heading}
      <div aria-label="工作流控制台" className="task-console-grid">
        <WorkflowTimeline task={task.data} />
        <section aria-label="版本与结果预览" className="task-pane task-preview">
          <h2>版本与结果</h2>
          {version ? (
            <VersionPreview version={version} />
          ) : task.data.attention?.draft ? (
            <ContentPreview
              content={task.data.attention.draft}
              label="最近一次 LLM 草稿"
              showSlides={false}
            />
          ) : task.data.result?.exercises?.length ? (
            <ExerciseSetPreview exercises={task.data.result.exercises} />
          ) : (
            <p>
              {task.data.status === "completed"
                ? "尚未生成版本。"
                : "结果将在工作流生成后显示。"}
            </p>
          )}
          {task.data.result?.score && (
            <ScoreSummary score={task.data.result.score} />
          )}
          {task.data.result?.artifacts?.length ? (
            <ArtifactList artifacts={task.data.result.artifacts} />
          ) : task.data.status === "completed" ? (
            <p>暂无可下载产物。</p>
          ) : null}
          {task.data.status === "completed" && (
            <TaskFeedbackControls taskId={task.data.id} />
          )}
          <CheckpointHistoryPanel taskId={task.data.id} />
        </section>
        <TaskActionPanel
          task={task.data}
          onAnswers={(answers) => attempt.mutateAsync(answers)}
          onManualReview={(feedback) => manualReview.mutateAsync(feedback)}
          onWrongBookSelection={(selection, selectedIds) =>
            wrongBookSelection.mutateAsync({ selection, selectedIds })
          }
          manualReviewRequested={manualReviewRequested}
        />
      </div>
    </section>
  );
}
