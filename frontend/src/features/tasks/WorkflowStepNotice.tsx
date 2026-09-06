import type { Task } from "../../api/tasks";
import { workflowStepMeta } from "./workflowStepMeta";

export function WorkflowStepNotice({ task }: { task: Task }) {
  const meta = workflowStepMeta(task);
  return (
    <section aria-label="当前步骤" className="task-pane workflow-step-notice">
      <h2>当前步骤：{meta.title}</h2>
      <p>{meta.description}</p>
      <dl>
        <div>
          <dt>下一步</dt>
          <dd>{meta.next}</dd>
        </div>
        <div>
          <dt>责任人</dt>
          <dd>{meta.owner}</dd>
        </div>
      </dl>
    </section>
  );
}
