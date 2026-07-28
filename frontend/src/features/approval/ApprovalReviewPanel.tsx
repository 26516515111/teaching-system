import type { ContentVersion } from "../../api/tasks";
import { ApprovalForm } from "./ApprovalForm";
import { VersionPreview } from "./VersionPreview";

interface Props {
  version: ContentVersion;
  onDecide: Parameters<typeof ApprovalForm>[0]["onDecide"];
}

export function ApprovalReviewPanel({ version, onDecide }: Props) {
  return (
    <div className="approval-grid">
      <section aria-label="当前待审批草稿" className="task-pane doc-pane">
        <h2>当前草稿</h2>
        <VersionPreview version={version} />
      </section>
      <aside aria-label="审批操作" className="task-pane approval-side">
        <h2>审批此版本</h2>
        <ApprovalForm versionId={version.id} onDecide={onDecide} />
      </aside>
    </div>
  );
}
