import { useState, type SyntheticEvent } from "react";

interface Props {
  versionId: string;
  onDecide: (
    decision: "approved" | "rejected",
    feedback?: string,
  ) => Promise<unknown>;
}
export function ApprovalForm({ versionId, onDecide }: Props) {
  void versionId;
  const [feedback, setFeedback] = useState("");
  const [error, setError] = useState<string>();
  const [pending, setPending] = useState(false);
  const [done, setDone] = useState(false);
  const [feedbackRequired, setFeedbackRequired] = useState(false);
  async function decide(
    event: SyntheticEvent,
    decision: "approved" | "rejected",
  ) {
    event.preventDefault();
    if (pending || done) return;
    const value = feedback.trim();
    if (decision === "rejected" && !value) {
      setFeedbackRequired(true);
      setError("请填写修改反馈");
      return;
    }
    setFeedbackRequired(false);
    setPending(true);
    setError(undefined);
    try {
      await onDecide(decision, decision === "rejected" ? value : undefined);
      setDone(true);
    } catch {
      setError("审批提交失败，请稍后重试。");
    } finally {
      setPending(false);
    }
  }
  return (
    <form className="approval-form">
      <label>
        修改建议
        <textarea
          aria-label="修改反馈"
          required={feedbackRequired}
          value={feedback}
          disabled={pending || done}
          onChange={(e) => setFeedback(e.target.value)}
          rows={2}
          placeholder="仅在要求修改时填写"
        />
      </label>
      {error && <p role="alert">{error}</p>}
      <div className="action-row">
        <button
          className="approval-approve"
          type="button"
          disabled={pending || done}
          onClick={(e) => void decide(e, "approved")}
        >
          批准
        </button>
        <button
          className="approval-reject"
          type="button"
          disabled={pending || done}
          onClick={(e) => void decide(e, "rejected")}
        >
          要求修改
        </button>
      </div>
      {done && <p role="status">决定已提交，工作流正在继续。</p>}
    </form>
  );
}
